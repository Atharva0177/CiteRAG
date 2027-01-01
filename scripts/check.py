"""Run credential-free routine checks; live model procedures stay separate."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_PROVIDER_CREDENTIAL = re.compile(r"nvapi-[A-Za-z0-9_-]{20,}")
_PRIVATE_KEY = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
_SKIPPED_DIRECTORIES = {
    ".git",
    ".next",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "storage",
    "venv",
}
_SCANNED_SUFFIXES = {".example", ".js", ".json", ".md", ".mjs", ".py", ".toml", ".ts", ".tsx", ".yaml", ".yml"}
# Browser source dirs that get bundled into the client (mirrors the scanned
# dirs in apps/web/tests/secret.test.ts). Built bundles are audited separately
# by apps/web/scripts/audit-secrets.mjs, so this guard covers source only.
_BROWSER_SOURCE_DIRS = ("lib", "app", "components")
_BROWSER_CODE_SUFFIXES = {".ts", ".tsx", ".js", ".mjs"}
# lib/config.ts declares the forbidden credential NAMES as a guard list (data);
# it never reads them from process.env, so naming them there is not a leak.
_BROWSER_SECRET_EXEMPT = {Path("lib") / "config.ts"}
_FORBIDDEN_ENV_ACCESS = re.compile(r"process\.env\.(?:NVIDIA_[A-Z_]*|NIM_[A-Z_]*|DATABASE_URL)\b")
_FORBIDDEN_KEY_LITERAL = re.compile(r"nvapi-[A-Za-z0-9]{8,}")


class CheckError(RuntimeError):
    """Raised when a routine check would violate repository safety policy."""


@dataclass(frozen=True)
class SourceFinding:
    path: Path
    line: int
    kind: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.kind}"


def scan_for_secrets(paths: Iterable[Path]) -> list[SourceFinding]:
    findings = []
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for line_number, line in enumerate(text.splitlines(), start=1):
            if _PROVIDER_CREDENTIAL.search(line):
                findings.append(SourceFinding(path, line_number, "possible provider credential"))
            if _PRIVATE_KEY.search(line):
                findings.append(SourceFinding(path, line_number, "private key material"))
    return findings


def scan_for_whitespace(paths: Iterable[Path]) -> list[SourceFinding]:
    findings = []
    for path in paths:
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if line != line.rstrip():
                findings.append(SourceFinding(path, line_number, "trailing whitespace"))
    return findings


def offline_environment(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    source = os.environ if environ is None else environ
    live_opt_in = source.get("CITERAG_ALLOW_LIVE_NIM", "false").strip().lower() in {"1", "true", "yes", "on"}
    if environ is None and live_opt_in:
        raise CheckError("Routine checks forbid live NIM use; run a separately authorized procedure")
    env = dict(source)
    env.pop("NVIDIA_API_KEY", None)
    env.update(
        {
            "CITERAG_ALLOW_LIVE_NIM": "false",
            "CITERAG_LIVE_CALL_REASON": "",
            "HF_HUB_OFFLINE": "1",
            "PIP_NO_INDEX": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "npm_config_offline": "true",
        }
    )
    return env


def _git_ignored(paths: list[Path]) -> set[Path]:
    """Subset of `paths` that git ignores (generated/vendored artifacts).

    The hygiene scan targets committed source. Gitignored files — build output
    (`.next`), vendored minified bundles copied into `public/`, caches — are
    regenerated, never committed, and carrying their formatting is not a source
    defect, so they must not be scanned.

    Uses `git ls-files --others --ignored` (stdout) rather than
    `git check-ignore --stdin`: the audit runs under `conda run`, which does not
    forward a child's stdin, so a `--stdin` probe silently reads nothing. A
    single stdout call resolves the whole ignored set; git is already a
    dependency via `git diff --check` in main().
    """
    if not paths:
        return set()
    proc = subprocess.run(
        ["git", "ls-files", "--others", "--ignored", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    ignored = set(proc.stdout.split("\0"))
    return {path for path in paths if path.relative_to(ROOT).as_posix() in ignored}


def _source_files() -> list[Path]:
    candidates = [
        path
        for path in ROOT.rglob("*")
        if not _SKIPPED_DIRECTORIES.intersection(path.relative_to(ROOT).parts)
        and path.is_file()
        and (not path.name.startswith(".env") or path.name == ".env.example")
        and path.suffix in _SCANNED_SUFFIXES
    ]
    ignored = _git_ignored(candidates)
    return [path for path in candidates if path not in ignored]


def _check_browser_sources() -> None:
    """Fast offline guard: browser source must not read provider credentials.

    Mirrors the authoritative source-level audit in apps/web/tests/secret.test.ts
    (built bundles are audited separately by apps/web/scripts/audit-secrets.mjs).
    Flags `process.env` reads of the NVIDIA/NIM/DATABASE_URL names and embedded
    `nvapi-` key literals in client source. lib/config.ts is exempt because it
    declares the forbidden names as a guard list, never reading them.
    """
    web_root = ROOT / "apps" / "web"
    for dirname in _BROWSER_SOURCE_DIRS:
        root = web_root / dirname
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in _BROWSER_CODE_SUFFIXES:
                continue
            rel = path.relative_to(web_root)
            if rel in _BROWSER_SECRET_EXEMPT:
                continue
            text = path.read_text(encoding="utf-8")
            if _FORBIDDEN_ENV_ACCESS.search(text):
                raise CheckError(f"Browser source reads a provider credential from process.env: {rel}")
            if _FORBIDDEN_KEY_LITERAL.search(text):
                raise CheckError(f"Browser source embeds a provider key literal: {rel}")


def _run(command: list[str], env: Mapping[str, str]) -> None:
    print("+ " + shlex.join(command), flush=True)
    subprocess.run(command, cwd=ROOT, env=env, check=True)


def main() -> None:
    env = offline_environment()
    sources = _source_files()
    findings = [*scan_for_secrets(sources), *scan_for_whitespace(sources)]
    if findings:
        raise CheckError("Source hygiene scan failed:\n" + "\n".join(str(finding) for finding in findings))
    _check_browser_sources()
    _run([sys.executable, "-m", "ruff", "check", "."], env)
    _run([sys.executable, "-m", "pytest", "-q"], env)
    _run(["git", "diff", "--check"], env)
    print("Offline checks passed; no hosted model procedure was invoked.")


if __name__ == "__main__":
    try:
        main()
    except CheckError as exc:
        raise SystemExit(f"ERROR: {exc}") from exc
