from __future__ import annotations

import codecs
import importlib.util
import platform
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path("E:/RAG")
OUTPUT = ROOT / "proof/P0/gpu_verification_2026-11-27/inventory.log"
lines = [
    "P0-T02 replacement inventory evidence",
    f"Captured: {datetime.now().astimezone().isoformat()}",
    "Purpose: replace missing host/WSL/Conda console evidence; read-only inventory only.",
    "Hosted NIM calls: none. Credentials/environment values: not collected.",
    "",
]


def emit(text=""):
    lines.append(text)
    print(text, flush=True)


def decode(data: bytes) -> str:
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    sample = data[:400]
    if sample.count(b"\x00") > len(sample) // 4:
        return data.decode("utf-16-le")
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace")


def run(command: list[str]) -> None:
    emit("$ " + subprocess.list2cmdline(command))
    result = subprocess.run(command, cwd=ROOT, capture_output=True, check=False)
    stdout = decode(result.stdout).rstrip()
    stderr = decode(result.stderr).rstrip()
    if stdout:
        emit(stdout)
    if stderr:
        emit(stderr)
    emit(f"[exit_code={result.returncode}]")
    emit()
    if result.returncode:
        raise RuntimeError(f"Inventory command failed with exit {result.returncode}")


try:
    emit("=== Windows OS ===")
    run([
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        "Get-CimInstance Win32_OperatingSystem | Select-Object Caption,BuildNumber | Format-List",
    ])
    emit("=== Windows GPU and driver ===")
    run(["nvidia-smi.exe"])
    emit("=== WSL version ===")
    run(["wsl.exe", "--version"])
    emit("=== Ubuntu, kernel, CPU, memory, swap, disk, GPU ===")
    run([
        "wsl.exe",
        "-d",
        "Ubuntu-24.04",
        "--",
        "bash",
        "-c",
        "printf '%s\\n' '--- /etc/os-release ---'; "
        "python3.12 -c \"from pathlib import Path; print(Path('/etc/os-release').read_text(), end='')\"; "
        "printf '%s\\n' '--- uname -a ---'; uname -a; "
        "printf '%s\\n' '--- nproc ---'; nproc; "
        "printf '%s\\n' '--- free -h ---'; free -h; "
        "printf '%s\\n' '--- df -h / /mnt/e ---'; df -h / /mnt/e; "
        "printf '%s\\n' '--- nvidia-smi ---'; nvidia-smi",
    ])
    emit("=== Existing Conda cv runtime ===")
    import torch
    import transformers

    emit("$ conda run -n cv python <local inventory helper>")
    properties = torch.cuda.get_device_properties(0)
    for key, value in {
        "python": platform.python_version(),
        "torch": torch.__version__,
        "torch_cuda": torch.version.cuda,
        "transformers": transformers.__version__,
        "cuda_available": torch.cuda.is_available(),
        "device_count": torch.cuda.device_count(),
        "device": properties.name,
        "compute_capability": torch.cuda.get_device_capability(0),
        "total_memory_bytes": properties.total_memory,
        "total_memory_gib": round(properties.total_memory / 1024**3, 3),
        "vllm_installed": importlib.util.find_spec("vllm") is not None,
        "docling_installed": importlib.util.find_spec("docling") is not None,
    }.items():
        emit(f"{key}={value}")
    emit("[exit_code=0]")
    emit()
    emit("Inventory commands completed successfully.")
finally:
    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
