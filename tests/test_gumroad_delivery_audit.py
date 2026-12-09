"""scripts/gumroad_delivery_audit.classify() — pure rules, fixtures only.

    python -m pytest tests/test_gumroad_delivery_audit.py -q
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.gumroad_delivery_audit import classify, load_integrity  # noqa: E402


def prod(desc="", files=(), price=4900, published=True, slug="abc", **kw):
    p = {"short_url": f"https://x.gumroad.com/l/{slug}", "name": "P", "published": published, "price": price,
         "description": desc, "files": list(files)}
    p.update(kw)
    return p


PDF = {"filetype": "pdf", "size": 120_000, "name": "guide"}
ZIP = {"filetype": "zip", "size": 90_000}


def integ(*entries, slug="abc"):
    """A probe result as load_integrity would expose it: slug -> parsed entries."""
    return {slug: [{"name": n, "readable": True} for n in entries]}


def write_json(payload):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(payload, f)
    f.close()
    return Path(f.name)


class TempJsonCase(unittest.TestCase):
    """Fixture that removes its temp file after each test."""

    def write_json(self, payload):
        path = write_json(payload)
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        return path


class TestClassify(unittest.TestCase):
    def test_promised_spreadsheet_missing(self):
        r = classify(prod("Includes a four-sheet docket tracker.", [PDF]))
        self.assertIn("PROMISES_SPREADSHEET_NOT_ATTACHED", r["issues"])

    def test_spreadsheet_attached_is_fine(self):
        r = classify(prod("Workbook (Excel) included.", [PDF, {"filetype": "xlsx", "size": 20_000}]))
        self.assertEqual(r["issues"], [])

    def test_zip_is_unverified_not_a_mismatch(self):
        r = classify(prod("Excel + PDF in one ZIP.", [{"filetype": "zip", "size": 90_000}]))
        self.assertEqual(r["issues"], ["ZIP_CONTENTS_UNVERIFIED"])

    def test_the_real_gpsr_listing_wording(self):
        r = classify(prod("YOU RECEIVE: PDF guide + PDF cost planner (Cost planner / SKU tracker). Instant download.",
                          [{"filetype": "pdf", "size": 18_208}]))
        self.assertIn("PROMISES_MORE_FILES_THAN_ATTACHED", r["issues"])

    def test_one_zip_bundle_for_several_promised_files_is_unverified_not_broken(self):
        # 2026-10-31: the repaired GPSR listing promises a PDF guide and an XLSX
        # planner, both inside one 20 KB bundle ZIP.
        r = classify(prod("YOU RECEIVE: PDF guide + XLSX cost planner workbook (Cost planner / SKU tracker).",
                          [{"filetype": "zip", "size": 20_209}]))
        self.assertNotIn("PROMISES_MORE_FILES_THAN_ATTACHED", r["issues"])
        self.assertIn("ZIP_CONTENTS_UNVERIFIED", r["issues"])

    def test_thin_paid_deliverable(self):
        r = classify(prod("A guide.", [{"filetype": "pdf", "size": 3_726}]))
        self.assertIn("THIN_DELIVERABLE", r["issues"])
        self.assertNotIn("THIN_DELIVERABLE", classify(prod("A guide.", [{"filetype": "pdf", "size": 3_726}],
                                                            price=0))["issues"])

    def test_published_without_files(self):
        self.assertIn("PUBLISHED_WITHOUT_DELIVERABLE", classify(prod("x", []))["issues"])
        self.assertNotIn("PUBLISHED_WITHOUT_DELIVERABLE", classify(prod("x", [], published=False))["issues"])

    def test_preview_file_flagged(self):
        r = classify(prod("Toolkit.", [PDF, {"filetype": "pdf", "size": 100_000, "name": "toolkit_preview"}]))
        self.assertIn("PREVIEW_FILE_DELIVERED", r["issues"])


class TestIntegrityCrossReference(TempJsonCase):
    """The probe that already opened every ZIP settles what the API cannot show.

    2026-12-06: ZIP_CONTENTS_UNVERIFIED was the largest issue count (69 of 137)
    while all 69 ZIPs had been fetched, parsed and read by data/delivery_integrity.json.
    """

    def test_evidence_clears_the_unverified_flag(self):
        r = classify(prod("Excel + PDF in one ZIP.", [ZIP]), integ("book.xlsx", "guide.pdf"))
        self.assertEqual(r["issues"], [])
        self.assertIs(r["zip_contents_verified"], True)

    def test_without_evidence_the_flag_stays(self):
        r = classify(prod("Excel + PDF in one ZIP.", [ZIP]), {})
        self.assertEqual(r["issues"], ["ZIP_CONTENTS_UNVERIFIED"])
        self.assertIs(r["zip_contents_verified"], False)

    def test_default_is_the_old_answer(self):
        r = classify(prod("Excel + PDF in one ZIP.", [ZIP]))
        self.assertEqual(r["issues"], ["ZIP_CONTENTS_UNVERIFIED"])
        self.assertIs(r["zip_contents_verified"], False)

    def test_proven_absent_is_reported_as_broken_not_unknown(self):
        # Opened, read, and no spreadsheet inside: that is a broken promise,
        # not an unanswered question.
        r = classify(prod("Excel + PDF in one ZIP.", [ZIP]), integ("guide.pdf", "readme.txt"))
        self.assertEqual(r["issues"], ["ZIP_NO_SPREADSHEET_INSIDE"])
        self.assertIs(r["zip_contents_verified"], True)

    def test_unreadable_entries_are_not_evidence(self):
        # The readability gate lives in load_integrity, so this goes through the
        # real wiring: probe file -> load_integrity -> classify.
        path = self.write_json({"results": [
            {"short_id": "abc", "verdict": "PASS",
             "files": [{"entries": [{"name": "book.xlsx", "readable": False}]}]},
        ]})
        self.assertEqual(load_integrity(path), {}, "an unreadable entry proves nothing")
        r = classify(prod("Excel + PDF in one ZIP.", [ZIP]), load_integrity(path))
        self.assertEqual(r["issues"], ["ZIP_CONTENTS_UNVERIFIED"])
        self.assertIs(r["zip_contents_verified"], False)

    def test_evidence_for_a_different_slug_does_not_apply(self):
        r = classify(prod("Excel + PDF in one ZIP.", [ZIP]), integ("book.xlsx", slug="other"))
        self.assertEqual(r["issues"], ["ZIP_CONTENTS_UNVERIFIED"])

    def test_integrity_cannot_clear_a_non_archive_listing(self):
        # A PDF that promises a spreadsheet is broken whether or not a probe ran;
        # the probe only ever speaks about archive contents.
        r = classify(prod("Includes a four-sheet docket tracker.", [PDF]), integ("book.xlsx"))
        self.assertEqual(r["issues"], ["PROMISES_SPREADSHEET_NOT_ATTACHED"])
        self.assertIs(r["zip_contents_verified"], None)

    def test_bundle_count_is_settled_by_the_probe(self):
        desc = "YOU RECEIVE: PDF guide + XLSX cost planner workbook (Cost planner)."
        two = classify(prod(desc, [ZIP]), integ("guide.pdf", "planner.xlsx"))
        self.assertEqual(two["issues"], [], "the ZIP really does carry both promised files")
        one = classify(prod(desc, [ZIP]), integ("guide.pdf"))
        # Two distinct facts, both proven by the same probe: no spreadsheet inside,
        # and only one file where several were promised.
        self.assertEqual(one["issues"], ["ZIP_NO_SPREADSHEET_INSIDE", "PROMISES_MORE_FILES_THAN_ATTACHED"])

    def test_no_archive_means_no_zip_field(self):
        r = classify(prod("Workbook (Excel) included.", [PDF, {"filetype": "xlsx", "size": 20_000}]), integ("x"))
        self.assertEqual(r["issues"], [])
        self.assertIs(r["zip_contents_verified"], None)


class TestLoadIntegrity(TempJsonCase):
    def test_missing_file_is_empty_not_an_error(self):
        self.assertEqual(load_integrity(Path(tempfile.gettempdir()) / "definitely_absent.json"), {})

    def test_unparseable_file_is_empty(self):
        fd, name = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        path = Path(name)
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        self.assertEqual(load_integrity(path), {})

    def test_keeps_only_passed_records_with_readable_entries(self):
        path = self.write_json({"results": [
            {"short_id": "ok", "verdict": "PASS", "files": [{"entries": [{"name": "a.xlsx", "readable": True}]}]},
            {"short_id": "failed", "verdict": "FAIL", "files": [{"entries": [{"name": "a.xlsx", "readable": True}]}]},
            {"short_id": "unreadable", "verdict": "PASS", "files": [{"entries": [{"name": "a.xlsx", "readable": False}]}]},
            {"short_id": "empty", "verdict": "PASS", "files": [{"entries": []}]},
            {"short_id": "no_file", "verdict": "PASS", "files": []},
        ]})
        self.assertEqual(list(load_integrity(path)), ["ok"])

    def test_aggregates_entries_across_several_files(self):
        path = self.write_json({"results": [
            {"short_id": "ok", "verdict": "PASS", "files": [
                {"entries": [{"name": "a.xlsx", "readable": True}]},
                {"entries": [{"name": "b.pdf", "readable": True}]},
            ]},
        ]})
        self.assertEqual([e["name"] for e in load_integrity(path)["ok"]], ["a.xlsx", "b.pdf"])

    def test_no_results_key_is_empty(self):
        self.assertEqual(load_integrity(self.write_json({"checked": 0})), {})


if __name__ == "__main__":
    unittest.main()
