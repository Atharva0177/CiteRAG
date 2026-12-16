"""P1-T04 offline tests: worker parse task + postprocess persistence.

Fake parser returns a recorded document; pytest never touches the live vLLM
path (lazy import in client). Raw stage output must persist losslessly.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from apps.api.db.models import Block, Page
from apps.parse_service.postprocess import raw_stages_payload
from apps.worker.tasks.parse import ParseError, parse_page

RAW_FULLPAGE = (
    "</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>"
    "<class_Text><bbox><x_100><y_200><x_300><y_400></bbox>hello"
)


def make_document(image_size: tuple[int, int], *, finish: str = "stop") -> dict:
    return {
        "inference": {"image_size": list(image_size), "requests": 1, "regions": []},
        "stages": {
            "fullpage": {"raw_out": RAW_FULLPAGE, "finish_reason": finish, "usage": {"completion_tokens": 42}},
            "crops": [],
        },
        "markdown": "hello",
        "blocks": [
            {
                "class": "Text",
                "bbox": [100 / image_size[0], 200 / image_size[1], 300 / image_size[0], 400 / image_size[1]],
                "bbox_pixels": [100, 200, 300, 400],
                "text": "hello",
                "html": "<p>hello</p>",
            },
        ],
        "warnings": [],
    }


class FakeParser:
    def __init__(self, document=None, error: Exception | None = None):
        self.document = document
        self.error = error
        self.seen_size = None

    def parse_double(self, image):
        self.seen_size = image.size
        if self.error:
            raise self.error
        return self.document


class FakeRepo:
    def __init__(self, page: Page):
        self.page = page
        self.blocks: list[Block] = []
        self.updates: list[tuple] = []

    def get_page(self, *, page_id: int):
        return self.page if page_id == self.page.id else None

    def set_page_parse_result(self, *, page_id, status, raw_output, parse_ms, error=None):
        self.updates.append((page_id, status, raw_output, parse_ms))

    def add_block(self, *, page_id, order_idx, class_, bbox_norm, bbox_px, bbox_pdf, text, html):
        b = Block(id=len(self.blocks) + 1, page_id=page_id, order_idx=order_idx, class_=class_,
                  bbox_norm=bbox_norm, bbox_px=bbox_px, bbox_pdf=bbox_pdf, text=text, html=html)
        self.blocks.append(b)
        return b


def make_page(tmp_path: Path, *, w=1240, h=1754, dpi=150, scale=0.48) -> tuple[Page, Path]:
    img = Image.new("RGB", (w, h), (255, 255, 255))
    p = tmp_path / "page_0001.png"
    img.save(str(p), format="PNG")
    page = Page(id=1, document_id=7, page_no=1, render_dpi=dpi, render_w=w, render_h=h,
                scale_to_pdf=scale, artifact_path="page_0001.png")
    return page, p


def test_parse_page_persists_raw_lossless_and_blocks(tmp_path):
    page, img = make_page(tmp_path)
    repo = FakeRepo(page)
    parser = FakeParser(document=make_document((1240, 1754)))
    result = parse_page(repo=repo, page_id=1, image_path=img, parser=parser)
    assert result["status"] == "done" and result["blocks"] == 1
    # raw stage output persisted unmodified, control tokens intact
    _, status, raw, parse_ms = repo.updates[-1]
    assert status == "done" and parse_ms is not None
    stages = json.loads(raw)
    assert stages["fullpage"]["raw_out"] == RAW_FULLPAGE
    assert "<x_100>" in raw and "</s><s><predict_bbox>" in raw
    # block row: both coordinate forms, hand-calc pdf = px * 0.48
    (b,) = repo.blocks
    assert b.order_idx == 0 and b.class_ == "Text"
    assert b.bbox_px == [100.0, 200.0, 300.0, 400.0]
    assert b.bbox_pdf == pytest.approx([48.0, 96.0, 144.0, 192.0])
    assert b.bbox_norm == pytest.approx([100 / 1240, 200 / 1754, 300 / 1240, 400 / 1754])
    assert b.text == "hello" and b.html == "<p>hello</p>"
    assert parser.seen_size == (1240, 1754)


def test_parse_page_size_mismatch_raises_no_failed_mark(tmp_path):
    page, img = make_page(tmp_path, w=1240, h=1754)
    repo = FakeRepo(page)
    parser = FakeParser(document=make_document((999, 999)))
    with pytest.raises(ParseError, match="page 1"):
        parse_page(repo=repo, page_id=1, image_path=img, parser=parser)
    # failure marking belongs to the P1-T05 retry layer, not parse_page
    assert not repo.updates
    assert not repo.blocks


def test_parse_page_parser_error_raises_no_failed_mark(tmp_path):
    page, img = make_page(tmp_path)
    repo = FakeRepo(page)
    parser = FakeParser(error=RuntimeError("vllm down"))
    with pytest.raises(ParseError, match="page 1.*vllm down"):
        parse_page(repo=repo, page_id=1, image_path=img, parser=parser)
    assert not repo.updates


def test_parse_page_truncated_output_rejected(tmp_path):
    page, img = make_page(tmp_path)
    repo = FakeRepo(page)
    parser = FakeParser(document=make_document((1240, 1754), finish="length"))
    with pytest.raises(ParseError, match="page 1"):
        parse_page(repo=repo, page_id=1, image_path=img, parser=parser)
    assert not repo.updates


def test_parse_page_unknown_page(tmp_path):
    page, img = make_page(tmp_path)
    repo = FakeRepo(page)
    with pytest.raises(ParseError, match="page 99"):
        parse_page(repo=repo, page_id=99, image_path=img, parser=FakeParser())


def test_raw_stages_payload_lossless():
    doc = make_document((10, 10))
    payload = raw_stages_payload(doc)
    assert json.loads(payload)["fullpage"]["raw_out"] == RAW_FULLPAGE
    assert payload == raw_stages_payload(doc)  # deterministic


def test_exact_parse_contract_constants():
    from apps.parse_service.client import PARSE_SAMPLING
    from apps.parse_service.smoke_gpu import TASK_PROMPT

    assert TASK_PROMPT == "</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>"
    assert PARSE_SAMPLING == {
        "max_tokens": 8744,
        "temperature": 0,
        "top_k": 1,
        "repetition_penalty": 1.1,
    }
