"""Direct Pinterest publishing (API v5): validation, gating, idempotency, and
the CLI. Fully offline — http/gate/token are injected, no network, no .env write,
no queue mutation except the explicit live-success path under tmp_path."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from channels import pinterest_publish as pp  # noqa: E402
import pinterest_publish as cli  # noqa: E402

BOARD = "1106619008379856440"
PIN = {
    "board_id": BOARD,
    "title": "13-Week Cash Flow Forecast",
    "description": "See every week's cash position for the next quarter. $19.",
    "link": "https://aekraft.gumroad.com/l/dliccs?utm_source=pinterest",
    "image_url": "https://galaxyaes-del.github.io/openclaw-factory/pins/b14-001.jpg",
}
ALLOW = SimpleNamespace(allowed=True, reason="ok")
DENY = SimpleNamespace(allowed=False, reason="live mutation disabled")


def boom(*a, **k):
    raise AssertionError("network must not be called")


# ── validation ──────────────────────────────────────────────────────────────

def test_validate_ok_normalizes():
    out = pp.validate_pin(PIN)
    assert out["board_id"] == BOARD and out["title"] == PIN["title"]


@pytest.mark.parametrize("field,value,frag", [
    ("title", "x" * 101, "title exceeds"),
    ("description", "x" * 501, "description exceeds"),
    ("board_id", "abc", "board_id"),
    ("link", "http://insecure.example", "link must"),
    ("image_url", "ftp://nope", "image_url must"),
    ("title", "", "title is required"),
])
def test_validate_rejects(field, value, frag):
    pin = dict(PIN, **{field: value})
    with pytest.raises(pp.PinValidationError) as e:
        pp.validate_pin(pin)
    assert frag in str(e.value)


def test_validate_reports_all_problems():
    pin = dict(PIN, board_id="x", link="http://x")
    with pytest.raises(pp.PinValidationError) as e:
        pp.validate_pin(pin)
    msg = str(e.value)
    assert "board_id" in msg and "link must" in msg


def test_build_body_shape():
    body = pp.build_body(pp.validate_pin(PIN))
    assert body["board_id"] == BOARD
    assert body["media_source"] == {"source_type": "image_url", "url": PIN["image_url"]}
    assert set(body) == {"board_id", "title", "description", "link", "media_source"}


# ── dry run / gating ────────────────────────────────────────────────────────

def test_dry_run_makes_no_network_call(tmp_path):
    res = pp.post_pin(PIN, offer_id="B13-001", dry_run=True, http=boom,
                      ledger_path=tmp_path / "l.jsonl")
    assert res["status"] == "DRY_RUN" and res["ok"] is True
    assert res["body"]["board_id"] == BOARD
    assert not (tmp_path / "l.jsonl").exists()


def test_live_blocked_without_channel_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_env_true", lambda name: False)
    res = pp.post_pin(PIN, offer_id="B13-001", dry_run=False, http=boom,
                      ledger_path=tmp_path / "l.jsonl", gate=ALLOW, token="t")
    assert res["status"] == "BLOCKED"
    assert "PINTEREST_LIVE_PUBLISH" in res["reason"]


def test_live_blocked_when_gate_denies(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_env_true", lambda name: True)
    res = pp.post_pin(PIN, offer_id="B13-001", dry_run=False, http=boom,
                      ledger_path=tmp_path / "l.jsonl", gate=DENY, token="t")
    assert res["status"] == "BLOCKED" and res["reason"] == DENY.reason


def test_live_blocked_without_token(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_env_true", lambda name: True)
    monkeypatch.setattr(pp, "_token", lambda: (_ for _ in ()).throw(pp.ConfigError("PINTEREST_ACCESS_TOKEN is not configured")))
    res = pp.post_pin(PIN, offer_id="B13-001", dry_run=False, http=boom,
                      ledger_path=tmp_path / "l.jsonl", gate=ALLOW)
    assert res["status"] == "BLOCKED" and "PINTEREST_ACCESS_TOKEN" in res["reason"]


# ── live success / failure / retry / idempotency ────────────────────────────

def test_live_success_records_and_hides_token(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_env_true", lambda name: True)
    calls = {}

    def fake_http(url, token, body):
        calls["url"], calls["token"], calls["body"] = url, token, body
        return 201, {"id": "999888777"}

    led = tmp_path / "l.jsonl"
    res = pp.post_pin(PIN, offer_id="B13-001", dry_run=False, http=fake_http,
                      ledger_path=led, gate=ALLOW, token="SECRET-TOKEN")
    assert res["status"] == "PUBLISHED" and res["pin_id"] == "999888777"
    assert res["url"].endswith("/pin/999888777/")
    assert calls["url"] == pp.API_URL and calls["body"]["board_id"] == BOARD
    assert "SECRET-TOKEN" not in json.dumps(res)
    rows = pp.read_ledger(led)
    assert rows and rows[-1]["status"] == "SUCCESS" and rows[-1]["pin_id"] == "999888777"
    assert "SECRET-TOKEN" not in led.read_text(encoding="utf-8")


def test_live_401_fails_and_records(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_env_true", lambda name: True)
    led = tmp_path / "l.jsonl"
    res = pp.post_pin(PIN, offer_id="B13-001", dry_run=False,
                      http=lambda u, t, b: (401, {"message": "unauthorized"}),
                      ledger_path=led, gate=ALLOW, token="t")
    assert res["status"] == "FAILED" and res["http_status"] == 401
    assert pp.read_ledger(led)[-1]["status"] == "FAILED"


def test_rate_limit_retries_then_succeeds(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_env_true", lambda name: True)
    seq = iter([(429, "slow down"), (201, {"id": "1"})])
    res = pp.post_pin(PIN, offer_id="B13-001", dry_run=False,
                      http=lambda u, t, b: next(seq), ledger_path=tmp_path / "l.jsonl",
                      gate=ALLOW, token="t", sleep=lambda s: None)
    assert res["status"] == "PUBLISHED" and res["pin_id"] == "1"


def test_network_error_retries_then_succeeds(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_env_true", lambda name: True)
    seq = iter([(0, "Timeout"), (201, {"id": "2"})])
    res = pp.post_pin(PIN, offer_id="B13-001", dry_run=False,
                      http=lambda u, t, b: next(seq), ledger_path=tmp_path / "l.jsonl",
                      gate=ALLOW, token="t", sleep=lambda s: None)
    assert res["status"] == "PUBLISHED" and res["pin_id"] == "2"


def test_idempotent_skips_already_published(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_env_true", lambda name: True)
    led = tmp_path / "l.jsonl"
    pp._record(led, event_type="pin_attempt", status="SUCCESS",
               offer_id="B13-001", board_id=BOARD, pin_id="old")
    res = pp.post_pin(PIN, offer_id="B13-001", dry_run=False, http=boom,
                      ledger_path=led, gate=ALLOW, token="t")
    assert res["status"] == "ALREADY_PUBLISHED" and res["ok"] is True


def test_invalid_pin_fails_closed_without_network(tmp_path, monkeypatch):
    monkeypatch.setattr(pp, "_env_true", lambda name: True)
    bad = dict(PIN, title="x" * 200)
    res = pp.post_pin(bad, offer_id="B13-001", dry_run=False, http=boom,
                      ledger_path=tmp_path / "l.jsonl", gate=ALLOW, token="t")
    assert res["status"] == "FAILED" and "invalid pin" in res["reason"]


# ── CLI ─────────────────────────────────────────────────────────────────────

def _queue_item(offer_id="B13-001", status="READY"):
    info = {
        "text": PIN["description"],
        "media": [PIN["image_url"]],
        "pinterestData": {"boardId": BOARD, "pinTitle": PIN["title"], "pinLink": PIN["link"]},
    }
    return {"offer_id": offer_id, "title": PIN["title"], "status": status,
            "when_local": "2026-12-11T10:00:00", "call": {"info": json.dumps(info)}}


def _write_queue(path, items):
    path.write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")


def test_cli_dry_run_does_not_mutate_queue_or_network(tmp_path, monkeypatch):
    q = tmp_path / "q.json"
    _write_queue(q, [_queue_item()])
    before = q.read_text(encoding="utf-8")
    seen = {}

    def fake_post(pin, **kw):
        seen.update(kw)
        return {"ok": True, "status": "DRY_RUN", "dry_run": True}

    monkeypatch.setattr(pp, "post_pin", fake_post)
    rc = cli.main(["--next", "1", "--queue", str(q), "--ledger", str(tmp_path / "l.jsonl")])
    assert rc == 0
    assert seen.get("dry_run") is True
    assert q.read_text(encoding="utf-8") == before


def test_cli_live_requires_confirm(tmp_path, monkeypatch):
    q = tmp_path / "q.json"
    _write_queue(q, [_queue_item()])
    called = {"n": 0}
    monkeypatch.setattr(pp, "post_pin", lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    rc = cli.main(["--next", "1", "--live", "--queue", str(q), "--ledger", str(tmp_path / "l.jsonl")])
    assert rc == 2 and called["n"] == 0


def test_cli_live_success_updates_queue(tmp_path, monkeypatch):
    q = tmp_path / "q.json"
    _write_queue(q, [_queue_item(), _queue_item(offer_id="B14-006")])
    monkeypatch.setattr(pp, "_env_true", lambda name: True)
    monkeypatch.setattr(pp, "_token", lambda: "t")
    monkeypatch.setattr(pp, "post_pin", lambda pin, **kw: {
        "ok": True, "status": "PUBLISHED", "pin_id": "777", "url": "https://www.pinterest.com/pin/777/",
    })
    rc = cli.main(["--next", "1", "--live", "--confirm-live", "--queue", str(q),
                   "--ledger", str(tmp_path / "l.jsonl")])
    assert rc == 0
    data = json.loads(q.read_text(encoding="utf-8"))
    published = [i for i in data["items"] if i["status"] == "PUBLISHED"]
    assert len(published) == 1
    assert published[0]["pinterest_pin_id"] == "777"
    assert published[0]["offer_id"] == "B13-001"


def test_cli_live_refuses_early_when_gate_or_token_missing(tmp_path, monkeypatch, capsys):
    q = tmp_path / "q.json"
    _write_queue(q, [_queue_item()])
    called = {"n": 0}
    monkeypatch.setattr(pp, "post_pin", lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    monkeypatch.setattr(pp, "_env_true", lambda name: False)
    rc = cli.main(["--next", "1", "--live", "--confirm-live", "--queue", str(q),
                   "--ledger", str(tmp_path / "l.jsonl")])
    err = capsys.readouterr().err
    assert rc == 2 and called["n"] == 0
    assert "PINTEREST_LIVE_PUBLISH" in err and "nothing was posted" in err


def test_cli_json_output_is_ascii_safe(tmp_path, capsys):
    # A Windows cp1252 console cannot decode an em dash emitted as UTF-8.
    q = tmp_path / "q.json"
    item = _queue_item()
    info = json.loads(item["call"]["info"])
    info["pinterestData"]["pinTitle"] = "Dash \u2014 title"
    item["title"] = info["pinterestData"]["pinTitle"]
    item["call"]["info"] = json.dumps(info, ensure_ascii=False)
    _write_queue(q, [item])
    rc = cli.main(["--check", "--json", "--queue", str(q), "--ledger", str(tmp_path / "l.jsonl")])
    out = capsys.readouterr().out
    assert rc == 0
    assert out.isascii(), "json output must survive a cp1252 console"
    assert json.loads(out)["summary"]["selected"] == 1
