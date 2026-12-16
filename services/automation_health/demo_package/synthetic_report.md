# Automation health audit

Generated at: 2026-10-29T12:00:00+00:00

## Summary

OK: 2, STALE: 1, FAILING: 1, INACTIVE: 1, UNKNOWN: 1

## Needs attention

- Weekly invoice reminder
- Lead form to CRM
- Review request mailer

## All workflows

| Workflow | Verdict | Active | Last status | Last success | Expected every | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| Order sync to sheet | OK | yes | success | 2026-10-29T11:00:05Z | 60 min | - |
| Weekly invoice reminder | STALE | yes | success | 2026-10-13T08:00:00Z | 10080 min | no successful run within 20160 minutes |
| Lead form to CRM | FAILING | yes | error | 2026-10-29T11:30:00Z | 15 min | latest execution error |
| Manual export | OK | yes | success | 2026-10-20T09:12:00Z | manual | - |
| Old Slack digest | INACTIVE | no | never | never | manual | workflow is switched off |
| Review request mailer | UNKNOWN | yes | never | never | manual | no execution evidence |

Scope: status and timing only; business results of successful runs need human review

Read-only audit: no workflow payloads, credentials or database were read.
