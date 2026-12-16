import base64
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "apps" / "parse_service"
MODEL_REVISION = "ea2e1fe486bea3e7d0d505df9bafa4ad562407a0"


def load_smoke_module():
    spec = importlib.util.spec_from_file_location("parse_smoke", SERVICE / "smoke_gpu.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_parse_service_files_and_official_runtime_pins_exist():
    expected = {
        "torch==2.11.0",
        "torchvision==0.26.0",
        "transformers==5.14.1",
        "huggingface-hub==1.24.0",
        "vllm==0.26.0",
    }
    requirements_path = SERVICE / "requirements.txt"
    constraints_path = SERVICE / "constraints.txt"

    assert (SERVICE / "start.sh").is_file()
    assert (SERVICE / "smoke_gpu.py").is_file()
    requirements = set(requirements_path.read_text(encoding="utf-8").splitlines())
    assert expected <= requirements
    for path in (requirements_path, constraints_path):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line and not line.startswith("#"):
                assert "==" in line, f"Unpinned dependency in {path.name}: {line}"


def test_start_script_reproduces_pinned_model_and_binds_loopback_only():
    script = (SERVICE / "start.sh").read_text(encoding="utf-8")

    assert MODEL_REVISION in script
    assert "--revision \"$MODEL_REVISION\"" in script
    assert "--local-dir \"$MODEL_REPO\"" in script
    assert 'PARSE_HOST:-127.0.0.1' in script
    assert 'NP_VLLM_MTP:-0' in script
    assert 'VLLM_WSL2_ENABLE_PIN_MEMORY:-1' in script
    assert 'PIP_TIMEOUT:-120' in script
    assert 'PIP_RETRIES:-10' in script
    assert 'GPU_MEMORY_UTILIZATION:-0.85' in script
    assert 'CUDA_HOME:-/usr/local/cuda' in script
    assert 'export PATH="$PARSE_VENV/bin:$CUDA_HOME/bin:$PATH"' in script
    assert 'exec "$PARSE_VENV/bin/python" "$SERVICE_DIR/server.py"' in script
    assert '--vllm "$PARSE_VENV/bin/vllm"' in script
    assert '--model-repo "$MODEL_REPO"' in script
    assert '--gpu-memory-utilization "$GPU_MEMORY_UTILIZATION"' in script
    assert 'export HF_HUB_OFFLINE=1' in script
    assert 'export TRANSFORMERS_OFFLINE=1' in script
    assert "NVIDIA_API_KEY" not in script


def test_smoke_help_does_not_import_gpu_or_server_dependencies():
    result = subprocess.run(
        [sys.executable, str(SERVICE / "smoke_gpu.py"), "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "tensor" in result.stdout
    assert "model-load" in result.stdout
    assert "request" in result.stdout


def test_http_payload_preserves_parse_contract():
    smoke = load_smoke_module()
    image = b"small-public-test-image"

    payload = smoke.build_chat_payload(image, model="nemotron-parse", max_tokens=8744)

    assert payload["model"] == "nemotron-parse"
    assert payload["temperature"] == 0
    assert payload["max_tokens"] == 8744
    assert payload["top_k"] == 1
    assert payload["repetition_penalty"] == 1.1
    assert payload["skip_special_tokens"] is False
    content = payload["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": smoke.TASK_PROMPT}
    assert content[1]["image_url"]["url"].endswith(base64.b64encode(image).decode("ascii"))
    assert "<pad>" not in content[0]["text"]
    json.dumps(payload)


@pytest.mark.parametrize("url", ["https://build.nvidia.com/v1", "http://192.168.1.2:8000/v1"])
def test_http_client_rejects_non_loopback_endpoints(url):
    smoke = load_smoke_module()

    with pytest.raises(ValueError, match="loopback"):
        smoke.validate_loopback_url(url)


def test_http_client_accepts_local_vllm_endpoint():
    smoke = load_smoke_module()

    assert smoke.validate_loopback_url("http://127.0.0.1:8000/v1") == "http://127.0.0.1:8000/v1"
