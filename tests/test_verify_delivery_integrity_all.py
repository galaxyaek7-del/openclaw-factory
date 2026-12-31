import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("vdi", ROOT / "scripts" / "verify_delivery_integrity.py")
vdi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vdi)


def test_all_product_ids_follows_pagination_and_dedupes(monkeypatch):
    pages = [
        {"products": [{"id": "p1", "short_url": "https://x/l/one"},
                      {"id": "p2", "short_url": "https://x/l/two"}],
         "next_page_key": "k2"},
        {"products": [{"id": "p2", "short_url": "https://x/l/two"},
                      {"id": "p3", "short_url": "https://x/l/three"}]},
    ]
    calls = []

    def fake_fetch(url, headers=None, timeout=45):
        calls.append(url)
        return 200, json.dumps(pages[len(calls) - 1]).encode()

    monkeypatch.setattr(vdi, "_fetch", fake_fetch)
    assert vdi._all_product_ids("tok") == [("p1", "one"), ("p2", "two"), ("p3", "three")]
    assert len(calls) == 2
    assert "page_key=k2" in calls[1]


def test_all_product_ids_refuses_partial_inventory_on_mid_walk_failure(monkeypatch):
    calls = []

    def fake_fetch(url, headers=None, timeout=45):
        calls.append(url)
        if len(calls) == 1:
            return 200, json.dumps({"products": [{"id": "p1", "short_url": "https://x/l/one"}],
                                    "next_page_key": "k2"}).encode()
        return 502, None

    monkeypatch.setattr(vdi, "_fetch", fake_fetch)
    try:
        vdi._all_product_ids("tok")
    except RuntimeError as exc:
        assert "refusing a partial --all inventory" in str(exc)
    else:
        raise AssertionError("partial pagination must not pass as a complete --all inventory")
