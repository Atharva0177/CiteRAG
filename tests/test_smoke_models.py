import json
from pathlib import Path

from apps.api import smoke_models
from apps.api.nim_gateway.transport import LIVE_REASON, FixtureSender

FIXTURES = Path(__file__).resolve().parent / "fixtures/nim"
SECRET = "cli-unit-test-secret"


class FakeLiveSender:
    instances = []

    def __init__(self, settings):
        self.settings = settings
        self.calls = []
        self.fixtures = FixtureSender(FIXTURES)
        self.__class__.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return None

    def send(self, request):
        self.calls.append(request.role)
        return self.fixtures.send(request)


def test_default_replay_has_five_passes_without_live_credentials(monkeypatch, capsys):
    monkeypatch.setenv("NVIDIA_API_KEY", SECRET)

    assert smoke_models.main([]) == 0

    output = capsys.readouterr().out
    assert "Offline replay passed; five roles; zero hosted calls." in output
    assert SECRET not in output
    assert [line.split(":")[0] for line in output.splitlines()[:5]] == [
        "embed",
        "rerank",
        "rewrite",
        "answer",
        "verify",
    ]


def test_current_paths_are_mistral_specific_and_do_not_overwrite_ultra_history():
    assert smoke_models.LIVE_OUTPUT == smoke_models.ROOT / "proof/P0/mistral_model_responses"
    assert smoke_models.LIVE_REPORT == smoke_models.ROOT / "proof/P0/mistral_hosted_smoke.md"
    assert smoke_models.OFFLINE_LOG == smoke_models.ROOT / "proof/P0/mistral_offline_check.log"
    assert smoke_models.REPLAY_LOG == smoke_models.ROOT / "proof/P0/mistral_replay.log"
    assert "mistral_offline_check.log" in smoke_models.OFFLINE_COMMAND
    assert "mistral_replay.log" in smoke_models.REPLAY_COMMAND
    assert smoke_models.LIVE_OUTPUT != smoke_models.ROOT / "proof/P0/model_responses"
    assert smoke_models.LIVE_REPORT != smoke_models.ROOT / "proof/P0/hosted_smoke.md"


def test_live_rejects_tracked_config_before_sender_construction(monkeypatch, capsys):
    constructed = False

    def forbidden_sender(settings):
        nonlocal constructed
        constructed = True
        raise AssertionError("sender must not be constructed")

    monkeypatch.setattr(smoke_models, "HttpxSender", forbidden_sender)
    assert smoke_models.main(["--live", "--settings", "config/settings.yaml"]) == 2
    assert constructed is False
    assert "storage/" in capsys.readouterr().err


def prepare_live_files(monkeypatch, tmp_path):
    config = tmp_path / "p0-t04-live.yaml"
    config.write_text(
        "environment: development\nfixtures_only: false\ndevelopment_user_id: dev-local\nlog_level: INFO\n",
        encoding="utf-8",
    )
    offline = tmp_path / "mistral_offline.log"
    replay = tmp_path / "mistral_replay.log"
    offline.write_text("Offline checks passed; no hosted model procedure was invoked.\n", encoding="utf-8")
    replay.write_text(
        "embed: passed\nrerank: passed\nrewrite: passed\nanswer: passed\nverify: passed\n"
        "Offline replay passed; five roles; zero hosted calls.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(smoke_models, "LIVE_SETTINGS_ROOT", tmp_path)
    monkeypatch.setattr(smoke_models, "OFFLINE_LOG", offline)
    monkeypatch.setattr(smoke_models, "REPLAY_LOG", replay)
    monkeypatch.setattr(smoke_models, "LIVE_OUTPUT", tmp_path / "mistral_model_responses")
    monkeypatch.setattr(smoke_models, "LIVE_REPORT", tmp_path / "mistral_hosted_smoke.md")
    monkeypatch.setattr(smoke_models, "_git_sha", lambda: "test-sha")
    monkeypatch.setattr(smoke_models, "_git_dirty", lambda: True)
    monkeypatch.setenv("NVIDIA_API_KEY", SECRET)
    monkeypatch.setenv("CITERAG_ALLOW_LIVE_NIM", "true")
    monkeypatch.setenv("CITERAG_LIVE_CALL_REASON", LIVE_REASON)
    return config


def test_gated_live_path_runs_five_primary_calls_and_persists_proof(monkeypatch, tmp_path):
    config = prepare_live_files(monkeypatch, tmp_path)
    FakeLiveSender.instances = []
    monkeypatch.setattr(smoke_models, "HttpxSender", FakeLiveSender)

    assert smoke_models.main(["--live", "--settings", str(config)]) == 0

    assert FakeLiveSender.instances[0].calls == ["embed", "rerank", "rewrite", "answer", "verify"]
    artifacts = sorted((tmp_path / "mistral_model_responses").glob("*.json"))
    assert len(artifacts) == 5
    assert all(json.loads(path.read_text(encoding="utf-8"))["outcome"] == "passed" for path in artifacts)
    report = (tmp_path / "mistral_hosted_smoke.md").read_text(encoding="utf-8")
    assert "Attempted primary calls: **5**" in report
    assert "Working tree dirty: `True`" in report
    assert SECRET not in report


def test_missing_successful_offline_log_blocks_all_calls(monkeypatch, tmp_path, capsys):
    config = prepare_live_files(monkeypatch, tmp_path)
    (tmp_path / "mistral_offline.log").write_text("failed\n", encoding="utf-8")
    FakeLiveSender.instances = []
    monkeypatch.setattr(smoke_models, "HttpxSender", FakeLiveSender)

    assert smoke_models.main(["--live", "--settings", str(config)]) == 2

    assert FakeLiveSender.instances == []
    assert "offline check evidence" in capsys.readouterr().err
