"""Pure listing-integrity assertions (Cycle 96, Phase 2.7 / Phase 6).

These are deterministic text checks with NO network and NO file I/O, so they
run in tests and in the daily ops pass alike. They exist because two live
listing defects were found by hand and must not silently return:

* GPSR ``fetmu`` — the description promises a *"PDF cost planner"* while the
  only attached file is the guide PDF and the real planner is an XLSX.  A
  listing must never claim a format it does not deliver.
* B12-001 — the page must not carry a stale ``$29`` once ``$14.99`` is the
  intended price.
"""

from __future__ import annotations

import re

_PRICE_RE = re.compile(r"\$\s?(\d+(?:\.\d{2})?)")


def detect_deliverable_format_mismatch(description: str, files: list[dict]) -> list[dict]:
    """Flag a description that claims a PDF deliverable it does not attach.

    ``files`` is a list of dicts with at least an optional ``name`` and/or the
    description text already containing the format word.  Returns a list of
    findings; empty means no mismatch detected.
    """
    findings: list[dict] = []
    desc = (description or "").lower()
    names = " ".join(str((f or {}).get("name") or "") for f in (files or [])).lower()
    file_count = len(files or [])
    names_known = bool(names.strip())

    # D2: text says a *PDF* cost planner / workbook / spreadsheet while no
    # attached file is identified as one.
    if re.search(r"pdf\s+(cost\s+planner|workbook|spreadsheet|template)", desc):
        has_matching = bool(re.search(r"\.pdf", names)) and bool(
            re.search(r"(cost|planner|workbook|spreadsheet|template)", names))
        if not has_matching:
            detail = ("description claims a 'PDF cost planner/workbook' but no attached file name matches it"
                      if names_known else
                      "description claims a 'PDF cost planner/workbook' but the attached file has no resolvable name to confirm it")
            findings.append({"code": "D2_FORMAT_MISMATCH", "severity": "critical", "detail": detail})

    # D1: a companion file is promised but only the guide is attached.
    if re.search(r"(cost\s+planner|companion|you receive)", desc) and file_count <= 1:
        findings.append({
            "code": "D1_MISSING_DELIVERABLE",
            "severity": "critical",
            "detail": f"description promises an extra deliverable but only {file_count} file(s) attached",
        })
    return findings


def detect_stale_price(text: str, expected_price: float) -> list[dict]:
    """Return any dollar amounts in ``text`` that disagree with ``expected_price``.

    ``$29`` on a page whose intended price is ``14.99`` is reported as stale.
    Amounts 5% above/below the expected value are treated as equal (rounding).
    Anchors like ``$0`` are ignored — they are not product prices.
    """
    findings: list[dict] = []
    seen: list[str] = []
    for m in _PRICE_RE.finditer(text or ""):
        raw = m.group(0)
        if raw in seen:
            continue
        seen.append(raw)
        val = float(m.group(1))
        if val == 0:
            continue
        if abs(val - expected_price) > max(0.5, expected_price * 0.05):
            findings.append({
                "code": "STALE_PRICE",
                "severity": "warning",
                "detail": f"found {raw} on a page whose intended price is ${expected_price:g}",
            })
    return findings
