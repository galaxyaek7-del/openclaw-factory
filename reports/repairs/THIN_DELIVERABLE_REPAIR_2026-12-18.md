# Thin Deliverable Repair - 2026-12-18

Status: **PREPARED_LOCAL_ONLY_NOT_UPLOADED**. No live listing or file was changed, no spend, no publishing.

The weekly Gumroad delivery audit (2026-12-14) and `scripts/doctor_round.py` still flag two live listings as `THIN_DELIVERABLE` (<10,000 bytes):

## blayvb - Freelancer Rate & Raise Calculator

- Live product: `W9FpZXpQB-fNiVCteT6Cow==` at `$14.99`; public URL https://aekraft.gumroad.com/l/blayvb.
- Before: 8922 bytes, `xlsx`, sha256 `aee8fc0b100345e7abc6e8a41487ddf551b5b7f235c6f4324827d1c6ab8a092d` (from `data/delivery_integrity.json`).
- Proposed replacement: `books/repair_2026-12-18/blayvb/B12-001_freelancer_rate_raise_calculator_v2.xlsx` - 15388 bytes, sha256 `0505657e2b6d64d9483c3050d4c38203176b3ed6234d2054bd05fe2b2ab920d7`, file test **PASS**.
- After: 7 sheets, 65 formulas; adds RateScenarios, Pricing & Raise Playbook, and written raise templates; fixes validation cells.
- Validation: file_testing_engine PASS with 7 sheets, 65 formulas, no blank sheets; no formula self-references.
- Limitation: No desktop Excel/LibreOffice installed on this machine, so formula results were not recalculated by an office engine. Verify in Excel/LibreOffice before upload.
- Proposed description change: After approval, review the live description and replace the untested Google Sheets claim with: 'Requires desktop Microsoft Excel or LibreOffice Calc for the live formulas. Google Sheets import was not tested for this version.' Also say 'seven-sheet workbook' if the description enumerates sheets. Do not change title or price.
- Apply (only after founder approval): Founder must approve the replacement. Then use a valid Gumroad write session/token to upload the v2 XLSX to product W9FpZXpQB-fNiVCteT6Cow==, keeping title, price and URL unchanged. Re-download the live attachment and compare SHA-256 to the after hash above; rerun the delivery audit and confirm blayvb has no THIN_DELIVERABLE and all sheet/formula checks pass.
- Rollback: Upload the original books/batch12/B12-001_freelancer_rate_raise_calculator.xlsx (hash above) back to the product and restore any edited description text. Keep the product published; no deletion needed.

## edgiq - UK Deposit Recovery Action Pack

- Live product: `A1LlQxtJJkdWbhrWG8tyww==` at `$29.00`; public URL https://aekraft.gumroad.com/l/edgiq.
- Before: 9198 bytes, `zip`, sha256 `b95e79fed7ce66e11f3f1041d04d529f993e698dfb7f4757d6e1c6531afb0048` (from `data/delivery_integrity.json`).
- Proposed replacement: `books/repair_2026-12-18/edgiq/uk_deposit_recovery_pack_v2.zip` - 20611 bytes, sha256 `08af61f94ed4cb756caf373758fbdac6fe4d80f71e2702a6740fa81465dd245b`, file test **PASS**.
- After ZIP contains: workbook (15222 B, 8 sheets, 37 formulas), guide PDF (8337 B, 3 pages), README (440 B).
- Fixes self-referencing/incorrect workbook formulas, replaces an arbitrary 79% recovery estimate with transparent scenario arithmetic, and adds jurisdiction/source guidance reviewed on 2026-12-18.
- Validation: file_testing_engine PASS for ZIP (3 members), XLSX (8 sheets, 37 formulas, no blank sheets), PDF (3 pages, 0 text overlaps, 0 in-word box glyphs); no formula self-references.
- Limitation: Information only, not legal advice; Scotland/Northern Ireland and England/Wales rules and scheme deadlines vary. No legal review by a qualified adviser and no office engine recalculation of XLSX formulas on this machine.
- Proposed description change: After approval, review live description and make clear the download contains an XLSX tracker + a PDF guide (and README). Keep the promise to a workbook/spreadsheet consistent with the ZIP. Avoid guaranteeing recovery; say the guide covers England and Wales, Scotland and Northern Ireland with official sources to verify deadlines.
- Apply (only after founder approval): Founder must approve the replacement. Then use a valid Gumroad write session/token to upload the v2 ZIP to product A1LlQxtJJkdWbhrWG8tyww==, keeping title, price and URL unchanged. Re-download the live ZIP, verify SHA-256 equals the after hash, unpack and check the three members, rerun the delivery audit and confirm edgiq has no THIN_DELIVERABLE or ZIP_CONTENTS_UNVERIFIED.
- Rollback: Upload the original books/uk_deposit_recovery_pack.zip (hash above) back to the product and restore any edited description text. Keep the product published; no deletion needed.

## Common constraints

- Prepared artifacts are under `books/repair_2026-12-18/`, which is ignored by `.gitignore` (paid deliverables must not be committed to the public repo).
- `scripts/doctor_round.py` added live cross-referencing of the newest delivery audit against the live registry (`live_delivery_flags`), so these two flags remain visible until fixed or unpublished.
- Existing founder approval queue item `763d12d252a8` (`gumroad:B12-001` create draft) predates the live listing and was not reused or modified.
- Apply requires: explicit founder approval, a valid Gumroad write token/session, and post-upload verification that the live file hash matches the hash above.
