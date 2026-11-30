from pathlib import Path

import pytest

from apps.parse_service import server


def test_vllm_command_preserves_p0_serving_contract(tmp_path):
    vllm = tmp_path / "venv" / "bin" / "vllm"
    model = tmp_path / "model"

    command = server.build_vllm_command(
        vllm_path=vllm,
        model_repo=model,
        host="127.0.0.1",
        port=8000,
        gpu_memory_utilization="0.85",
    )

    assert command == [
        str(vllm),
        "serve",
        str(model),
        "--served-model-name",
        "nemotron-parse",
        "--trust-remote-code",
        "--dtype",
        "bfloat16",
        "--distributed-executor-backend",
        "uni",
        "--tensor-parallel-size",
        "1",
        "--data-parallel-size",
        "1",
        "--max-model-len",
        "16384",
        "--max-num-seqs",
        "4",
        "--max-num-batched-tokens",
        "16384",
        "--gpu-memory-utilization",
        "0.85",
        "--no-enable-prefix-caching",
        "--limit-mm-per-prompt",
        '{"image":1}',
        "--attention-config",
        '{"flash_attn_version":3}',
        "--chat-template",
        str(model / "chat_template.jinja"),
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
    ]


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.2", "build.nvidia.com"])
def test_vllm_command_rejects_non_loopback_hosts(host, tmp_path):
    with pytest.raises(ValueError, match="loopback"):
        server.build_vllm_command(
            vllm_path=tmp_path / "vllm",
            model_repo=tmp_path / "model",
            host=host,
            port=8000,
            gpu_memory_utilization="0.85",
        )


def test_serve_validates_local_paths_before_exec(tmp_path, monkeypatch):
    executed = []
    monkeypatch.setattr(server.os, "execv", lambda path, command: executed.append((path, command)))

    with pytest.raises(FileNotFoundError, match="vLLM executable"):
        server.serve(
            vllm_path=tmp_path / "missing-vllm",
            model_repo=tmp_path / "missing-model",
            host="127.0.0.1",
            port=8000,
            gpu_memory_utilization="0.85",
        )

    assert executed == []
    assert Path(server.__file__).is_file()
