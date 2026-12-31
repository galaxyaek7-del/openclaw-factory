import importlib.util
from pathlib import Path
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("sph", ROOT / "scripts" / "sales_path_health.py")
sph = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sph)


def test_probe_pass_and_missing_text(monkeypatch):
    class Resp:
        status = 200
        def __init__(self, body): self._body = body
        def read(self): return self._body
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(sph.urllib.request, "urlopen", lambda req, timeout=25: Resp(b"Ship Voyage Charter TCE"))
    assert sph.probe("https://x", "Ship Voyage Charter TCE")["verdict"] == "PASS"
    monkeypatch.setattr(sph.urllib.request, "urlopen", lambda req, timeout=25: Resp(b"other"))
    assert sph.probe("https://x", "Ship Voyage Charter TCE")["verdict"] == "FAIL"


def test_probe_http_error_is_fail(monkeypatch):
    def boom(req, timeout=25):
        raise HTTPError(req.full_url, 404, "Not Found", {}, None)
    monkeypatch.setattr(sph.urllib.request, "urlopen", boom)
    r = sph.probe("https://x", "Ship Voyage Charter TCE")
    assert r["http"] == 404 and r["verdict"] == "FAIL"
