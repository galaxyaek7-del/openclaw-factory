#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Nightly regression gate for the modules that keep the factory selling and safe (2026-11-06).

The founder's rule is "improve it without breaking it". A change by anyone (an agent, a parallel session, a half-finished
local edit) that breaks a gate, a publisher, a monitor or the digest should show up the same day, not when a product fails
to publish. This runs a CURATED set of fast test files (not the whole suite: it is too heavy to run at once, see CLAUDE.md)
and records the result in data/regression_status.json, which the stage check (R1), the doctor round and the digest read.

    python scripts/factory_regression.py --once     # loop step: at most once a day
    python scripts/factory_regression.py --now      # run now, whatever the gate says
Read-only with respect to the factory: it writes only data/regression_status.json (+ its day state).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "regression_status.json"
STATE = ROOT / "data" / "regression_state.json"

# Gates and money path, monitors and doctor, tools added in the 2026-11 cycle. Missing files are skipped and reported.
PY_TESTS = [
    "test_demand_gate", "test_standing_authorization", "test_publish_approved_daily", "test_publish_batch14", "test_write_gate",
    "test_write_scope", "test_publication_authorization", "test_publication_clearance", "test_quality_gate_policy",
    "test_gumroad_publisher", "test_product_registry", "test_simulate_first_signal", "test_autonomy_selfcheck", "test_autonomy_daily",
    "test_founder_digest", "test_doctor_round", "test_connector_intake", "test_listing_health", "test_company_scorecard",
    "test_company_protection_check", "test_global_readiness_audit", "test_auto_publish_site", "test_auto_publish_site_tree",
    "test_tool_pages_daily", "test_n8n_workflow_health", "test_n8n_sensing_catchup", "test_n8n_notification_selfcheck", "test_telegram_bind", "test_telegram_direct",
    "test_unpublish_duplicate_listing", "test_unpublish_zero_price_listings", "test_repair_listing_mojibake", "test_arms_exercise_coverage", "test_research_chain_daily", "test_data_integrity_check", "test_funnel_report", "test_digital_discovery",     "test_attach_pending_covers", "test_untracked_source_snapshot", "test_build_bundle", "test_agent_kpis",
    "test_pinterest_queue", "test_pin_destination_audit", "test_metricool_payload", "test_social_distribution",
    # 2026-12-09: classify() gained the delivery_integrity cross-reference and
    # n8n_workflow_health gained the MANUAL_ONLY verdict — both were unguarded.
    "test_gumroad_delivery_audit",
    # 2026-12-09: the MCP read-only tools were never gated either, which is how
    # LOG_SOURCES["server_errors"] shipped pointing at a file nothing wrote and
    # stayed dead. The guard that now catches it lives in this file.
    "test_gf_mcp_tools",
    # 2026-12-09: the connector intake path. The operating doctrine requires a
    # connector round every session. test_connector_intake and
    # test_metricool_payload were already gated above; the other four were not,
    # so a regression in the registry, the live-connector engine, Paddle or the
    # payment-evidence path would have shipped silent.
    "test_connector_registry", "test_live_connectors",
    "test_paddle_connector", "test_payment_evidence_connector",
    # 2026-12-09: these four cover code that was changed or relied on during the
    # 2026-12-09 session and were still ungated — the error handler and the crash
    # handlers both exercise server.js, health_checks.js decides what /health
    # reports, and start_factory_supervised.ps1 is how the factory is brought back
    # up after a /STOP.
    "test_start_factory_supervised",
    # 2026-12-09: the DeepSeek provider path. server.js now resolves its model
    # through lib/llm_client.js -> lib/agent_runtime.js::activeProvider, so a
    # regression there silently changes which backend every LLM route calls.
    # Verified green (4 passed) before listing.
    "test_deepseek_client",
    # 2026-12-09: the two Node registries vs mission_control_api._ENDPOINTS.
    # Nothing cross-checked them, so a section renamed on one side only ships
    # as a Mission Control button that fails at click time. Hand-audited clean
    # (0 missing of 7 action + 206 service sections); this keeps it true.
    # Mutation-proven: a bogus section in ACTION_REGISTRY fails it. 0.6s.
    "test_registry_dispatch",
    # 2026-12-09: the gate was curated and deliberately small (52 of 675 test
    # files), which is fine — CLAUDE.md forbids running the whole bundle at once.
    # But it had left out two categories that a regression in either would ship
    # silent and expensive: the security suite, and the money-path write gates.
    # All 11 below were verified passing before being listed (133 tests, 12.87s).
    # path_safety guards the book_generator output path; publish_protection and
    # release_gate are the doctrine's publish gates; approve_products is what
    # actually records a named approval; truth_first/reality_audit are the two
    # modules that keep numbers honest.
    "test_path_safety", "test_publish_protection", "test_release_gate",
    # 2026-12-10: locks distributor.py's operational product lock -- the live
    # protected product (EU AI Act Toolkit) must never be touched by automation
    # except through an explicit allow_protected=True founder opt-in. Verified
    # 5/5 passing before listing; temp ledger/protection paths, stub arm only.
    "test_distributor_protected",
    "test_approve_products", "test_gf_ops_smoke", "test_write_guard",
    "test_publish_queue_write_gate", "test_platform_write_gate",
    # 2026-12-10: authoritative spec of the 2026-11-28 gate reform -- advisory
    # profit_score/quarantine do not block, per-item publish approval is required,
    # launch checklist needs all three, and write_gate binds per-item approval to
    # the exact offer_id (the confused-deputy fix in d1867eb0). Verified 5/5.
    "test_gate_reform_20261128",
    "test_connection_verifier", "test_truth_first", "test_reality_audit",
    # 2026-12-10: three-way reconciliation (internal/platform/commission) and the
    # truth-first invariant that an OBSERVED order is NEVER promoted to verified
    # revenue. Pure matcher, injected platform export, temp journals only. 18/18.
    "test_reconciliation_three_way",
    # 2026-12-10: product-state reconciliation -- exactly one primary state per
    # product, never purchasable without a real checkout, and revenue_verified
    # never set True from raw finance_data (truth-first). Injected fixtures only.
    "test_product_state_reconciliation",
    # 2026-12-10: payment-evidence reconciliation -- market pricing evidence is
    # REAL but never a Galaxy Forge sale; apply mode writes a plain URL string
    # and the real quote (dry-run by default). Temp ledgers only. 15/15.
    "test_reconcile_payment_evidence",
    # 2026-12-10: platform-vs-internal revenue reconciliation. Never modifies
    # finance_data; a test/synthetic/dry_run internal sale never inflates the
    # internal total (the DELETE-ME name marker alone is too weak). 17/17.
    "test_commercial_reconciliation",
    # 2026-12-10: truth-first / fail-closed safety packages that were tracked but
    # never gated. Market evidence is never a sale, no fake pricing evidence, a
    # publish path stays fail-closed in cycle 91, the Gumroad gate is truthful,
    # Paddle checkout writes stay safe, and no affiliate links are committed.
    # Verified 35/35 in 7.8s; live paths are redirected to the test overlay.
    "test_market_evidence_separation", "test_pricer_no_fake_evidence",
    "test_publish_failclosed_cycle91", "test_gumroad_truthful_gate",
    "test_paddle_checkout_write_safety", "test_no_committed_affiliate_links",
    # 2026-12-10: second truth-first / disclosure batch. ROI is never a vanity
    # metric, the sales path is audited, pending sales are only "verified" with
    # evidence, revenue freshness is enforced, thin listings disclose, and
    # evidence completeness holds. Verified 66/66 in 23.3s.
    "test_roi_vanity_metric", "test_sales_path_audit",
    "test_pending_verified_sales", "test_revenue_freshness",
    "test_thin_listing_disclosures", "test_evidence_completeness",
    # 2026-12-10: financial_connectivity locks provider/settlement honesty and now
    # states plainly that its "verified" figure is sales-ledger gross + commissions,
    # NOT revenue_read_model (orders.jsonl + reconciliation), and that the two
    # observed ledgers are never silently merged. Verified 31/31 in 0.85s.
    "test_financial_connectivity",
    # 2026-12-11: direct Pinterest publishing (API v5) is the reliable
    # replacement for the blocked Metricool MCP path. Offline tests lock
    # strict validation, the double live gate (PINTEREST_LIVE_PUBLISH +
    # write_gate), idempotency, bounded retries, token non-leakage, and the
    # CLI's queue-immutability on dry-run. Verified 22/22 before listing.
    "test_pinterest_publish",
    # 2026-12-09: health_trend.py is the Python mirror lib/health_trend.js
    # feeds; it is consumed live by resilience_monitor/ceo_score/ceo_brain/
    # enterprise_operations/tool_intelligence. It and its freshness gate were
    # never gated. test_execution_governance proves the freshness guard reads
    # the recorder's real `at` key and reports a 123-day-frozen stream stale,
    # not "fresh". Both verified passing before listing.
    "test_health_trend", "test_execution_governance",
    # 2026-12-09: publish_readiness_daily.py read `recorded_at` from
    # gumroad_auth_state.json, but gumroad_auth_watch.py stamps `at` -- so it
    # reported STALE for every real session. It was ungated, which is how it
    # rotted (its own stale-session test also used the wrong key and a
    # hardcoded 2026-11-20 filename). Now pinned on the real `at` key.
    "test_publish_readiness",
    # 2026-12-10: draft_adr_post() read any caller-supplied adr_path (arbitrary
    # file read: .env, /etc/passwd). Now confined to OpenClaw_Brain/00_Governance
    # and .md; this pins the containment helper and that the guard runs before
    # the AI provider is ever called.
    "test_build_in_public_adr_containment",
    # 2026-12-10: security regression suites the (gitignored) audit harness ran
    # were never in the gate, so they could rot unnoticed. test_path_safety was
    # already gated; test_phase37a_security (4 tests) was not. Adding it here
    # makes the gate — not just a local audit — enforce it.
    "test_phase37a_security",
]
# 2026-12-09: the supervisor and the founder-alert path were never gated even
# though the supervisor is what killed the loop five times. Guard both, plus the
# hang-watchdog fix that charges modern-standby sleep instead of killing a
# healthy child on resume.
JS_TESTS = ["test_factory_loop_demand_gate", "test_attribution_filter", "test_ops_retry", "test_telegram_direct",
            "test_factory_loop_ops_daily_control", "test_umrah_assistant", "test_umrah_agency", "test_scout_brief_v2", "test_gf_outbound_utm",
            "test_run_node_script",
            "test_supervisor", "test_supervisor_stop_rotation", "test_supervisor_hang_watchdog",
            "test_founder_alert", "test_pending_founder_alerts",
            # 2026-12-09: the writer behind the whitelisted `server_errors` source.
            "test_server_error_log",
            # 2026-12-09: the half the module test cannot see — that server.js
            # actually calls it. The whole defect was a whitelisted source whose
            # file nothing wrote; a test of lib/server_error_log.js alone would
            # have passed while the wiring stayed missing.
            "test_server_error_log_wiring",
            # 2026-12-09: the server's own error/crash paths, the health checks
            # behind /health, and the agent runtime — all touched or relied on in
            # this session and all previously ungated. test_agent_chain_e2e is the
            # file whose fixtures once landed in data/agent_executions.jsonl.
            "test_server_error_handler", "test_server_crash_handlers",
            "test_health_checks", "test_agent_runtime", "test_agent_chain_e2e",
            # 2026-12-09: the JS half of the provider path (lib/llm_client.js).
            # Verified green (4/4) before listing.
            "test_llm_client",
            # 2026-12-09: same gap as the Python side — security and core
            # infrastructure were never gated. jsonl is the read path every
            # ledger uses; factory_heartbeat_stop is the heartbeat the hang
            # watchdog charges against, so a regression there re-opens the
            # 5-kill defect this session fixed; health_trend backs /health.
            # All 11 verified passing before being listed.
            "test_jsonl", "test_factory_heartbeat_stop",
            "test_factory_loop_log_rotation", "test_health_trend",
            "test_p0_security", "test_login_security", "test_security_p1",
            "test_security_factory_qa_auth", "test_index_html_xss_fix",
            "test_ingestion_hardening", "test_harden_file_acls",
            # 2026-12-10: guards lib/qa_engine.js confineToRepoRoot — the boundary
            # behind /api/qa/evaluate's caller-supplied filePath. It was referenced
            # only by the gitignored audit harness, never by the gate, so a
            # regression in the traversal guard would not have failed CI.
            "test_qa_engine_path_safety"]


def child_env(dotenv_path=None):
    """The environment for gate subprocesses: like CI, never the loop's .env.

    The loop loads .env into its process, so the midnight gate inherited real
    provider keys and flag values that CI never has. test_agent_chain_e2e.js
    then took a different code path and failed every midnight while passing in
    a clean shell and in CI. Strip every key named in .env so the gate tests
    the same hermetic configuration CI tests.
    """
    env = dict(os.environ, PYTHONIOENCODING="utf-8", CI="true")
    path = Path(dotenv_path) if dotenv_path else ROOT / ".env"
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            k, sep, _ = line.strip().partition("=")
            if sep and k.strip() and not k.strip().startswith("#"):
                env.pop(k.strip(), None)
    except OSError:
        pass
    return env


def _run(cmd, timeout):
    t = time.time()
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                       env=child_env())
    return p, round(time.time() - t, 1)


def parse_pytest(out):
    """-> (passed, failed, [failing test ids]) from pytest's -q -rf output."""
    failed_ids = re.findall(r"^FAILED (\S+)", out, re.M)
    m_pass = re.search(r"(\d+) passed", out)
    m_fail = re.search(r"(\d+) failed", out)
    m_err = re.search(r"(\d+) error", out)
    failed = int(m_fail.group(1)) if m_fail else 0
    failed += int(m_err.group(1)) if m_err else 0
    return (int(m_pass.group(1)) if m_pass else 0), failed, failed_ids


_SECRET_ASSIGN = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|AUTH)[A-Z0-9_]*)\s*[=:]\s*\S+")
_LONG_OPAQUE = re.compile(r"\b[A-Fa-f0-9]{32,}\b|\b[A-Za-z0-9+/_-]{40,}={0,2}\b")


def redacted_tail(stdout="", stderr="", limit=1200):
    """A short, secret-free excerpt of a failed test's output.

    Two consecutive midnight gate runs failed on test_agent_chain_e2e.js with
    no evidence beyond the filename, so the next failure must be diagnosable.
    Env-style assignments and long opaque runs are removed before storage.
    """
    text = "\n".join(part for part in (stdout or "", stderr or "") if part).strip()
    text = _SECRET_ASSIGN.sub(r"\1=<redacted>", text)
    text = _LONG_OPAQUE.sub("<redacted>", text)
    return text[-limit:]



def run_gate(py=PY_TESTS, js=JS_TESTS, tests_dir=ROOT / "tests", runner=_run):
    files = [str(tests_dir / f"{n}.py") for n in py if (tests_dir / f"{n}.py").exists()]
    skipped = [f"{n}.py" for n in py if not (tests_dir / f"{n}.py").exists()]
    failures, passed, failed, durations = [], 0, 0, {}
    if files:
        p, secs = runner([sys.executable, "-m", "pytest", "-q", "-rf", "-p", "no:cacheprovider", *files], 900)
        durations["pytest"] = secs
        pa, fa, ids = parse_pytest(p.stdout + p.stderr)
        passed, failed = passed + pa, failed + fa
        failures += ids or ([f"pytest exit {p.returncode}"] if p.returncode not in (0,) and not fa else [])
        if p.returncode != 0 and not fa and not ids:
            failed += 1
    js_pass = js_fail = 0
    node_output = {}
    for n in js:
        f = tests_dir / f"{n}.js"
        if not f.exists():
            skipped.append(f"{n}.js")
            continue
        p, secs = runner(["node", str(f)], 300)
        durations[n] = secs
        if p.returncode == 0:
            js_pass += 1
        else:
            js_fail += 1
            failures.append(f"{n}.js")
            node_output[f"{n}.js"] = redacted_tail(p.stdout, p.stderr)
    result = {"python": {"files": len(files), "passed": passed, "failed": failed}, "node": {"files": js_pass + js_fail, "passed_files": js_pass, "failed_files": js_fail},
              "failed": failed + js_fail, "failures": failures[:30], "skipped_missing": skipped, "seconds": durations}
    if node_output:
        result["node_output"] = node_output
    return result


def run_once(now=None, force=False, out=OUT, state=STATE, gate=run_gate):
    now = now or datetime.now(timezone.utc)
    today = now.date().isoformat()
    try:
        last = json.loads(Path(state).read_text(encoding="utf-8")).get("last_day")
    except (OSError, ValueError):
        last = None
    if last == today and not force:
        return {"action": "none", "detail": f"regression gate already ran for {today}"}
    res = gate()
    doc = {"at": now.isoformat(timespec="seconds"), **res}
    for path, payload in ((out, doc), (state, {"last_day": today})):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(str(path) + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    py, nd = res["python"], res["node"]
    return {"action": "failed_tests" if res["failed"] else "ok",
            "detail": f"python {py['passed']} passed/{py['failed']} failed in {py['files']} files; node {nd['passed_files']}/{nd['files']} files ok"
                      + (f"; FAILING: {', '.join(res['failures'][:4])}" if res["failed"] else "")}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        r = run_once(force="--now" in argv)
    except Exception as e:  # noqa: BLE001 reported to the loop, never thrown
        r = {"action": "failed", "detail": f"{type(e).__name__}: {str(e)[:200]}"}
    sys.stdout.write(json.dumps(r, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
