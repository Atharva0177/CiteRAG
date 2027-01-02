"""WSL-side parse agent: exposes nemotron_parse.DocumentParser over loopback HTTP.

``nemotron_parse`` (the Nemotron-3.5-Parse double-pass inference package) only
exists in the WSL2 parse venv (``storage/parse-service/venv``), never in the
Windows cv env, while the production ingestion path (``run_ingestion`` /
``parse_page``) must run on Windows against PostgreSQL. This agent bridges the
two: it runs inside WSL under the parse venv python, wraps
``DocumentParser`` (backend = the local vLLM server on 127.0.0.1:8000/v1), and
serves ``parse_double`` over a tiny loopback HTTP API on port 8123. The Windows
driver (``scripts/reingest_gold.py --phase parse``) sends the rendered page PNG
and receives the postprocessed document dict, so every production code path
(validation, postprocess, block persistence, retries) stays untouched.

Run inside WSL (from repo root):

    storage/parse-service/venv/bin/python scripts/parse_agent_wsl.py

Endpoints:
    GET  /health -> 200 {"status": "ok"}
    POST /parse  {"image_b64": "<png>"} -> the DocumentParser.parse_double dict
"""

from __future__ import annotations

import base64
import io
import json
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "nemotron-parse"
TASK_PROMPT = "</s><s><predict_bbox><predict_classes><output_markdown><predict_text_in_pic>"
PARSE_SAMPLING = {"max_tokens": 8744, "temperature": 0, "top_k": 1, "repetition_penalty": 1.1}
VLLM_BASE_URL = "http://127.0.0.1:8000/v1"
AGENT_HOST = "127.0.0.1"
AGENT_PORT = 8123


class LocalVLLMBackend:
    """Mirror of apps.parse_service.client.LocalVLLMBackend (no repo imports)."""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def __call__(self, image, *, prompt: str, stage: str, settings) -> dict:
        if stage not in {"fullpage", "crop"} or prompt != TASK_PROMPT:
            raise ValueError("double-pass backend accepts only the exact full-page/crop prompt")
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        encoded = base64.b64encode(stream.getvalue()).decode("ascii")
        payload = {
            "model": MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": TASK_PROMPT},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
                    ],
                }
            ],
            "temperature": settings.temperature,
            "max_tokens": settings.max_tokens,
            "top_k": settings.top_k,
            "repetition_penalty": settings.repetition_penalty,
            "top_p": settings.top_p,
            "seed": settings.seed,
            "skip_special_tokens": False,
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer EMPTY"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=1800) as response:
            body = json.load(response)
        choice = body["choices"][0]
        return {
            "raw_out": choice["message"].get("content") or "",
            "finish_reason": choice.get("finish_reason"),
            "usage": body.get("usage", {}),
        }


def _build():
    from nemotron_parse.inference import DocumentParser, GenerationSettings

    return DocumentParser(
        backend=LocalVLLMBackend(VLLM_BASE_URL),
        model=MODEL,
        fullpage=GenerationSettings(**PARSE_SAMPLING),
        crop=GenerationSettings(**PARSE_SAMPLING),
        merge_policy="alternatives",
    )


_PARSER = None


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # route to stderr, quiet
        print(f"[parse-agent] {self.address_string()} {fmt % args}", flush=True)

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            body = json.dumps({"status": "ok"}).encode()
            self.send_response(200)
        else:
            body = b'{"error": "not found"}'
            self.send_response(404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        if self.path != "/parse":
            self.send_response(404)
            self.end_headers()
            return
        global _PARSER
        length = int(self.headers.get("Content-Length", "0"))
        try:
            request_body = json.loads(self.rfile.read(length))
            from PIL import Image

            image = Image.open(io.BytesIO(base64.b64decode(request_body["image_b64"]))).convert("RGB")
            if _PARSER is None:
                _PARSER = _build()
            document = _PARSER.parse_double(image)
            body = json.dumps(document, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
        except Exception as exc:  # surface the failure to the driver, not a hang
            body = json.dumps({"error": f"{type(exc).__name__}: {exc}"}).encode("utf-8")
            self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    server = ThreadingHTTPServer((AGENT_HOST, AGENT_PORT), _Handler)
    print(f"parse agent listening on http://{AGENT_HOST}:{AGENT_PORT} (vLLM backend {VLLM_BASE_URL})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if _PARSER is not None:
            try:
                _PARSER.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()