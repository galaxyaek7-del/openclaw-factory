import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import pin_destination_audit as pa  # noqa: E402

TODAY = date(2026, 11, 7)
NOSLEEP = lambda s: None  # noqa: E731


def row(oid="P1", day="2026-11-08", link=None):
    return {"offer_id": oid, "scheduled_for": f"{day} 18:00 (Pinterest account time)",
            "link": link or f"https://x.gumroad.com/l/a?utm_source=pinterest&utm_content={oid.lower()}-pinterest-v1"}


def ledger(tmp_path, rs):
    p = tmp_path / "l.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rs), encoding="utf-8")
    c = tmp_path / "c.json"
    c.write_text(json.dumps({"data": {"products": [{"id": "P1", "price_cents": 2900}]}}), encoding="utf-8")
    return p, c


def run(tmp_path, rs, fetch):
    p, c = ledger(tmp_path, rs)
    return pa.audit(14, TODAY, fetch, p, c, pause=0, sleep=NOSLEEP)


def test_ok_needs_200_instock_and_the_catalog_price(tmp_path):
    ok = lambda url: (200, '{"price": "29"} InStock')  # noqa: E731
    assert [r["status"] for r in run(tmp_path, [row()], ok)] == ["OK"]
    wrong = lambda url: (200, '{"price": "39"} InStock')  # noqa: E731
    assert [r["status"] for r in run(tmp_path, [row()], wrong)] == ["BROKEN"]
    gone = lambda url: (200, "<html>sold out</html>")  # noqa: E731
    assert [r["status"] for r in run(tmp_path, [row()], gone)] == ["BROKEN"]


def test_rate_limit_is_unknown_not_a_dead_listing_and_old_or_far_pins_are_skipped(tmp_path):
    limited = lambda url: (429, "")  # noqa: E731
    assert [r["status"] for r in run(tmp_path, [row()], limited)] == ["UNKNOWN"]
    rs = [row(day="2026-11-01"), row(day="2026-12-30"), row(day="2026-11-09")]
    assert len(run(tmp_path, rs, lambda url: (200, '{"price": "29"} InStock'))) == 1


def test_untagged_link_is_a_warning(tmp_path):
    r = run(tmp_path, [row(link="https://x.gumroad.com/l/a")], lambda url: (200, '{"price": "29"} InStock'))[0]
    assert r["status"] == "WARN" and "utm_content" in r["detail"]


def test_public_cadence_reads_the_newest_public_pin():
    xml = ("<rss><channel>"
           "<item><pubDate>Thu, 26 Nov 2026 11:01:00 +0000</pubDate></item>"
           "<item><pubDate>Fri, 27 Nov 2026 11:02:00 +0000</pubDate></item>"
           "</channel></rss>")
    c = pa.public_cadence(rss_url="x", fetch=lambda url: (200, xml),
                          now=datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc))
    assert c["state"] == "OBSERVED" and c["last_pin_at"].startswith("2026-11-27")
    assert c["age_hours"] > 200 and c["pins_in_feed"] == 2


def test_public_cadence_is_unknown_when_the_feed_is_unreachable():
    assert pa.public_cadence(rss_url="x", fetch=lambda url: (403, ""))["state"] == "UNKNOWN"
    def boom(url):
        raise TimeoutError("blocked")
    assert pa.public_cadence(rss_url="x", fetch=boom)["state"] == "UNKNOWN"


def test_batch_rows_reads_the_builder_top_level_fields(tmp_path):
    p = tmp_path / "b.json"
    p.write_text(json.dumps({"items": [{
        "offer_id": "B13-001", "scheduled_local": "2026-12-16T10:00:00",
        "destination_url": "https://x.gumroad.com/l/a?utm_content=b13-001-pinterest-v1",
        "image_url": "https://img.example/a.jpg",
    }]}), encoding="utf-8")
    r = pa.batch_rows(p)[0]
    assert r["offer_id"] == "B13-001" and r["scheduled_for"] == "2026-12-16"
    assert r["link"].startswith("https://x.gumroad.com") and r["image_url"].endswith("a.jpg")


def test_batch_rows_falls_back_to_the_call_info(tmp_path):
    info = {"media": ["https://img.example/b.jpg"],
            "pinterestData": {"pinLink": "https://x.gumroad.com/l/b?utm_content=b13-002-pinterest-v1"}}
    p = tmp_path / "b.json"
    p.write_text(json.dumps({"items": [{
        "offer_id": "B13-002", "when_local": "2026-12-17T10:00:00",
        "call": {"info": json.dumps(info)},
    }]}), encoding="utf-8")
    r = pa.batch_rows(p)[0]
    assert r["scheduled_for"] == "2026-12-17"
    assert r["link"].startswith("https://x.gumroad.com/l/b")
    assert r["image_url"] == "https://img.example/b.jpg"
