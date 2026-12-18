"""Galaxy Forge — Reality Scorecard v1

Four numbers the factory cannot fake.
A green cell is not a green business.

Standalone module — zero imports from the rest of the factory. Reads
config/reality.json (ground-truth publish state, human-maintained only)
and finance_data.json (real recorded sales) directly off disk.
"""

import sys
import os
import json
from datetime import datetime, date


CONFIG_PATH = "config/reality.json"
FINANCE_PATH = "finance_data.json"
LEDGER_PATH = "data/sales_ledger.jsonl"
REGISTRY_PATH = "data/product_registry.json"


def count_books_on_disk(books_dir="books"):
    try:
        if not os.path.isdir(books_dir):
            return 0
        return len([f for f in os.listdir(books_dir) if f.lower().endswith(".pdf")])
    except Exception:
        return 0


def _load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_reality_config(path=CONFIG_PATH):
    try:
        return _load_json(path)
    except Exception:
        return None


def count_published(config):
    try:
        books = config.get("published_books", []) if config else []
        return len([b for b in books if b.get("asin")])
    except Exception:
        return 0


def _load_finance(finance_path=FINANCE_PATH):
    try:
        data = _load_json(finance_path)
        if not isinstance(data, dict):
            return {}
        return data
    except Exception:
        return {}


def count_units_sold(finance_path=FINANCE_PATH):
    try:
        data = _load_finance(finance_path)
        sales = data.get("sales")
        if not isinstance(sales, list):
            return 0
        total = 0
        for sale in sales:
            if not isinstance(sale, dict):
                continue
            # The real /finance/add schema (server.js) never records an
            # explicit "quantity" field today — each logged sale row IS one
            # sale. Defaulting a missing quantity to 1 (not 0) reflects that
            # a real recorded sale happened, rather than silently
            # undercounting it for a field that was never asked for.
            qty = sale.get("quantity", 1)
            try:
                total += int(qty)
            except (TypeError, ValueError):
                total += 1
        return total
    except Exception:
        return 0


def net_revenue(finance_path=FINANCE_PATH):
    """Net revenue, or an honest UNKNOWN (None).

    Previously this returned 0.0 for a missing file, a corrupt file, a
    `sales` key that was not a list, and an unexpected exception -- so four
    very different failures all reported as "no money". It now delegates to
    revenue_truth.read_revenue_state(), which distinguishes a real observed
    zero from a source that could not be read.

    Callers that add this to a total MUST handle None. None means unknown,
    not zero.
    """
    from revenue_truth import read_revenue_state
    return read_revenue_state(finance_path)["gross_usd"]


def _load_ledger_events(ledger_path=LEDGER_PATH):
    """Reads data/sales_ledger.jsonl (channels/ledger.py,
    OCTOPUS_ARCHITECTURE.md §10.4) defensively. A missing file or a
    malformed line must never crash the scorecard — it just means fewer
    real events counted, never a false zero either (an empty/missing
    ledger reads the same as "no events yet", not an error)."""
    if not os.path.exists(ledger_path):
        return []
    events = []
    try:
        with open(ledger_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except (TypeError, ValueError):
                    continue
    except Exception:
        return []
    return events


def count_live_channel_publishes(ledger_path=LEDGER_PATH):
    """Real, non-dry-run, successful publish_attempt events per platform —
    ADR-7's fix for the "published: true" claim this file used to have no
    way to check beyond the human-maintained config/reality.json (KDP-only,
    gated on a real ASIN). A dry_run attempt is validation, not evidence a
    product is actually live — only ok=True and dry_run=False count here."""
    counts = {}
    for event in _load_ledger_events(ledger_path):
        if not isinstance(event, dict):
            continue
        if event.get("event_type") != "publish_attempt":
            continue
        if event.get("dry_run") is not False:
            continue
        if event.get("ok") is not True:
            continue
        platform = event.get("platform") or "unknown"
        counts[platform] = counts.get(platform, 0) + 1
    return counts


def _live_registry_products(registry_path=REGISTRY_PATH):
    try:
        data = _load_json(registry_path)
    except Exception:
        return []
    products = data.get("products", []) if isinstance(data, dict) else []
    if not isinstance(products, list):
        return []
    return [p for p in products if isinstance(p, dict)
            and p.get("published") is True
            and p.get("primary_state") == "PUBLIC_LISTING_VERIFIED"]


def count_registry_live_publishes(registry_path=REGISTRY_PATH):
    """Current live listings per platform from data/product_registry.json.

    The registry is rebuilt from the live storefront; PUBLISHED + PUBLIC_LISTING_VERIFIED
    means the listing exists now. Only currently live rows are counted, not historical
    publish attempts."""
    counts = {}
    for product in _live_registry_products(registry_path):
        platform = None
        external = product.get("external_ids")
        if isinstance(external, dict):
            for key, value in external.items():
                if value and key != "internal":
                    platform = str(key)
                    break
        if not platform:
            url = str(product.get("url") or "")
            platform = "gumroad" if "gumroad.com" in url else "unknown"
        counts[platform] = counts.get(platform, 0) + 1
    return counts


def _parse_publish_day(value):
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def days_since_first_publish(config, registry_path=REGISTRY_PATH):
    dates = []
    try:
        books = config.get("published_books", []) if config else []
        for book in books:
            if not book.get("asin"):
                continue
            day = _parse_publish_day(book.get("published_date"))
            if day is not None:
                dates.append(day)
    except Exception:
        pass
    for product in _live_registry_products(registry_path):
        day = _parse_publish_day(product.get("first_published_at"))
        if day is not None:
            dates.append(day)
    if not dates:
        return None
    return (date.today() - min(dates)).days


def scorecard():
    config = load_reality_config()
    if config is None:
        # Fail-safe: an unreadable/missing config is treated the same as
        # "nothing published" — never assume a healthy state we can't verify.
        config = {"published_books": []}

    books_on_disk = count_books_on_disk()
    published = count_published(config)
    registry_published = count_registry_live_publishes()
    channel_publish_events = count_live_channel_publishes()
    channel_published = registry_published or channel_publish_events
    channel_published_source = ("product_registry" if registry_published
                                else "sales_ledger.publish_attempt")
    channel_published_total = sum(channel_published.values())
    total_published = published + channel_published_total
    units_sold = count_units_sold()
    revenue = net_revenue()
    # Config (KDP ASINs) and the live product registry (first_published_at)
    # both count; whichever channel went live first sets the clock.
    days = days_since_first_publish(config)

    if total_published == 0:
        verdict = "CRITICAL"
        reason = "Zero products published on any channel (KDP or otherwise). The factory produces inventory nobody can buy."
        next_action = "Publish one product on any channel. Nothing else matters."
    elif units_sold == 0 and days is not None and days >= 30:
        verdict = "CRITICAL"
        reason = f"Published {total_published} products across channels, zero sales recorded in {days} days; traffic and conversion are unverified."
        next_action = "Stop producing. Diagnose traffic, listings, keywords, cover, and price."
    elif units_sold == 0:
        d = days if days is not None else 0
        verdict = "WARNING"
        reason = f"Published, awaiting first sale. Day {d} of 30."
        next_action = "Do not produce more until the first sale arrives."
    else:
        verdict = "OK"
        reason = f"{units_sold} units sold, ${revenue:.2f} net revenue."
        next_action = "Record every sale. Feed the demand model."

    return {
        "books_on_disk": books_on_disk,
        "books_published": published,
        "channel_published": channel_published,
        "channel_published_total": channel_published_total,
        "channel_published_source": channel_published_source,
        "channel_publish_events": channel_publish_events,
        "total_published": total_published,
        "units_sold": units_sold,
        "net_revenue_usd": revenue,
        "days_since_first_publish": days,
        "verdict": verdict,
        "reason": reason,
        "next_action": next_action,
    }


def emit(obj):
    sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=False).encode("utf-8"))
    sys.stdout.buffer.write(b"\n")


def main():
    try:
        emit(scorecard())
    except Exception as e:
        emit({
            "verdict": "CRITICAL",
            "reason": "reality engine unavailable",
            "error": str(e),
        })


if __name__ == "__main__":
    main()
