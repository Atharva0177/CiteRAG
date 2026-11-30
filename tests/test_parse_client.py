import hashlib
import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from apps.parse_service import client
from apps.parse_service.render import RenderedPage

RAW_TITLE = "<x_0.01><y_0.02>Synthetic heading<x_0.4><y_0.1><class_Title>"
RAW_TABLE = "<x_0.1><y_0.2>\\begin{tabular}{cc}A & B\\end{tabular}<x_0.8><y_0.7><class_Table>"


def parsed_document(*, image_size=(100, 200), raw=RAW_TITLE, blocks=None):
    return {
        "raw_out": raw,
        "markdown": "# Synthetic heading",
        "blocks": blocks
        or [
            {
                "class": "Title",
                "bbox": [0.01, 0.02, 0.4, 0.1],
                "bbox_pixels": [1, 4, 40, 20],
                "text": "Synthetic heading",
                "content": "Synthetic heading",
            }
        ],
        "warnings": [],
        "coordinate_frame": "content_normalized",
        "stages": {
            "fullpage": {"raw_out": raw, "finish_reason": "stop", "usage": {"total_tokens": 20}},
            "crops": [],
        },
        "inference": {
            "model": "nemotron-parse",
            "mode": "double",
            "merge_policy": "alternatives",
            "image_size": list(image_size),
            "regions": [],
            "requests": 1,
        },
    }


def rendered_page():
    image = Image.new("RGB", (100, 200), "white")
    stream = BytesIO()
    image.save(stream, format="PNG")
    return RenderedPage(
        image=image,
        png_bytes=stream.getvalue(),
        metadata={
            "dpi": 150,
            "initial_size": [100, 200],
            "actual_size": [100, 200],
            "scale_to_pdf": [0.48, 0.48],
        },
    )


def sample(kind="digital"):
    return {
        "id": kind,
        "kind": kind,
        "file": f"{kind}.pdf",
        "page_number": 1,
        "sha256": hashlib.sha256(kind.encode()).hexdigest(),
        "expected_text": ["Synthetic heading"],
    }


@pytest.mark.parametrize("stage", ["fullpage", "crop"])
def test_http_backend_uses_exact_parse_contract_for_each_stage(monkeypatch, stage):
    requests = []
    response = BytesIO(
        json.dumps(
            {
                "choices": [
                    {"message": {"content": RAW_TITLE}, "finish_reason": "stop"},
                ],
                "usage": {"total_tokens": 20},
            }
        ).encode()
    )
    monkeypatch.setattr(
        client.urllib.request,
        "urlopen",
        lambda request, timeout: requests.append((request, timeout)) or response,
    )
    backend = client.LocalVLLMBackend("http://127.0.0.1:8000/v1")
    settings = SimpleNamespace(
        max_tokens=8744,
        temperature=0,
        top_k=1,
        repetition_penalty=1.1,
        top_p=1.0,
        seed=0,
    )

    result = backend(
        Image.new("RGB", (2, 2), "white"),
        prompt=client.TASK_PROMPT,
        stage=stage,
        settings=settings,
    )

    request, timeout = requests[0]
    payload = json.loads(request.data)
    assert timeout == 1800
    assert request.full_url == "http://127.0.0.1:8000/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer EMPTY"
    assert payload["messages"][0]["content"][0] == {"type": "text", "text": client.TASK_PROMPT}
    assert payload["max_tokens"] == 8744
    assert payload["temperature"] == 0
    assert payload["top_k"] == 1
    assert payload["repetition_penalty"] == 1.1
    assert payload["top_p"] == 1.0
    assert payload["seed"] == 0
    assert payload["skip_special_tokens"] is False
    assert result == {"raw_out": RAW_TITLE, "finish_reason": "stop", "usage": {"total_tokens": 20}}


def test_parser_factory_sets_both_stage_settings_and_double_pass(monkeypatch):
    created = {}

    class Settings:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class Parser:
        def __init__(self, **kwargs):
            created.update(kwargs)

    monkeypatch.setattr(client, "_parser_types", lambda: (Parser, Settings))

    parser = client.build_parser("http://127.0.0.1:8000/v1")

    assert isinstance(parser, Parser)
    assert created["model"] == "nemotron-parse"
    assert created["merge_policy"] == "alternatives"
    assert isinstance(created["backend"], client.LocalVLLMBackend)
    expected = {"max_tokens": 8744, "temperature": 0, "top_k": 1, "repetition_penalty": 1.1}
    assert created["fullpage"].kwargs == expected
    assert created["crop"].kwargs == expected


def test_validate_document_requires_raw_control_tokens_and_actual_size():
    document = parsed_document()

    client.validate_document(document, image_size=(100, 200))

    invalid = parsed_document(raw="Synthetic heading without controls")
    with pytest.raises(ValueError, match="control tokens"):
        client.validate_document(invalid, image_size=(100, 200))
    wrong_size = parsed_document(image_size=(200, 100))
    with pytest.raises(ValueError, match="actual render size"):
        client.validate_document(wrong_size, image_size=(100, 200))
    truncated = parsed_document()
    truncated["stages"]["fullpage"]["finish_reason"] = "length"
    with pytest.raises(ValueError, match="truncated"):
        client.validate_document(truncated, image_size=(100, 200))


def test_assemble_proof_retains_raw_stages_blocks_coordinates_and_fallback(tmp_path):
    source = tmp_path / "digital.pdf"
    source.write_bytes(b"digital")
    crop = {
        "raw_out": RAW_TABLE,
        "finish_reason": "stop",
        "usage": {"total_tokens": 30},
        "crop_id": "page__000",
    }
    document = parsed_document()
    document["stages"]["crops"] = [crop]
    document["inference"]["requests"] = 2
    document["inference"]["regions"] = [{"label": "Table"}]

    proof = client.assemble_proof(
        sample=sample(),
        source_path=source,
        rendered=rendered_page(),
        document=document,
        runtime={"git_sha": "test-sha", "python": "3.12.15"},
    )

    assert proof["status"] == "passed"
    assert proof["raw_output"] == RAW_TITLE
    assert proof["raw_stages"]["crops"][0]["raw_out"] == RAW_TABLE
    assert proof["postprocessed"]["blocks"][0]["bbox_pdf"] == [0.48, 1.92, 19.2, 9.6]
    assert proof["render"]["pixels_sha256"] == hashlib.sha256(rendered_page().image.tobytes()).hexdigest()
    assert proof["double_pass"] == {
        "request_count": 2,
        "region_count": 1,
        "crop_count": 1,
        "overlap_hypotheses": [],
    }
    assert proof["fallback"]["docling"] == {
        "activated": False,
        "result": "not_run",
        "reason": "local parser succeeded",
    }


def test_overlap_observation_is_limited_to_same_class_table_chart_regions():
    blocks = [
        {"class": "Table", "bbox_pixels": [0, 0, 100, 100]},
        {"class": "Table", "bbox_pixels": [50, 50, 150, 150]},
        {"class": "Text", "bbox_pixels": [50, 50, 150, 150]},
    ]

    observations = client.overlap_observations(blocks)

    assert len(observations) == 1
    assert observations[0]["block_indices"] == [0, 1]
    assert observations[0]["class"] == "Table"
    assert observations[0]["intersection_over_union"] == pytest.approx(2500 / 17500)


def test_run_samples_writes_success_and_failure_without_hiding_aggregate_failure(tmp_path, monkeypatch):
    fixtures = tmp_path / "fixtures"
    output = tmp_path / "proof"
    fixtures.mkdir()
    (fixtures / "digital.pdf").write_bytes(b"digital")
    (fixtures / "table.pdf").write_bytes(b"table")
    monkeypatch.setattr(client, "render_pdf_page", lambda *args, **kwargs: rendered_page())

    class Parser:
        def parse_double(self, image):
            if image is None:
                raise AssertionError("image required")
            if self.calls == 1:
                raise RuntimeError("synthetic transport failure")
            self.calls += 1
            return parsed_document()

        calls = 0

    results = client.run_samples(
        samples=[sample(), sample("table")],
        fixtures_dir=fixtures,
        output_dir=output,
        parser=Parser(),
        runtime={"git_sha": "test-sha"},
    )

    assert [result["status"] for result in results] == ["passed", "failed"]
    assert (output / "parse_digital.json").is_file()
    assert (output / "overlay_digital.png").is_file()
    failure = json.loads((output / "parse_table.json").read_text())
    assert failure["status"] == "failed"
    assert failure["error"] == {"type": "RuntimeError", "message": "synthetic transport failure"}
    assert failure["fallback"]["docling"]["activated"] is False
    assert not (output / "overlay_table.png").exists()
    assert client.overall_status(results) == 1


def test_client_help_does_not_import_live_parser_dependencies():
    result = subprocess.run(
        [sys.executable, "-m", "apps.parse_service.client", "--help"],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "--fixtures-dir" in result.stdout
    assert "--output-dir" in result.stdout
