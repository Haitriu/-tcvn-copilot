import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from data_verify import check, digest, validate_ocr


class DataTests(unittest.TestCase):
    def test_integrity_and_scope(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "batch"
            root.mkdir()
            file = Path(tmp) / "raw"
            file.write_bytes(b"fixture")
            sha = digest(file)
            with self.assertRaises(ValueError):
                check(root, "../raw", sha)
            file = file.rename(root / "raw")
            self.assertEqual(check(root, "raw", sha), file)
            file.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                check(root, "raw", sha)

    def test_review_only(self):
        record = {"source": "fixture", "raw_sha256": "a", "normalized_sha256": "b"}
        page = {
            **record,
            "original_normalized_sha256": "b",
            "text": "x",
            "page": 2,
            "word_count": 1,
            "mean_word_confidence": 93,
            "status": "needs_review",
        }
        validate_ocr(record, 2, page)
        for change in ({"page": 1}, {"raw_sha256": "c"}, {"status": "active"}, {"mean_word_confidence": 101}):
            with self.assertRaises(ValueError):
                validate_ocr(record, 2, page | change)
        validate_ocr(
            record,
            2,
            page
            | {"status": "empty_or_unreadable", "word_count": 0, "text": "", "mean_word_confidence": None},
        )


class RegistryTests(unittest.TestCase):
    def test_quarantine(self):
        import json

        from data_registry import LEGAL, PROCESS, build

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "tcvn-data-20261222/legal-additions"
            folder.mkdir(parents=True)
            (folder / "official-records-verified-v3.json").write_text("[]")
            (root / "catalog.json").write_text('{"sources":[]}')
            (root / "source").write_bytes(b"test")
            record = {
                "source": "https://datafiles.chinhphu.vn/test",
                "official_record": "https://vanban.chinhphu.vn/test",
                "raw_path": "source",
                "license": "fixture",
                "received_at": "fixture",
                "sha256": digest(root / "source"),
            }
            (root / "official-records.json").write_text(
                json.dumps(
                    {
                        "x": {
                            "official_record": record["official_record"],
                            "links": [record["source"]],
                            "fields": {},
                        }
                    }
                )
            )
            (root / "manifest.json").write_text(
                json.dumps([record | {"attachment_kind": k} for k in ["future-annex", "historical-review"]])
            )
            rows = build(root, [(LEGAL, ".")])["collections"][LEGAL]
            self.assertEqual([r["state"] for r in rows], ["future_hold", "historical_hold"])
            self.assertIsNone(rows[0]["effective_date_as_published"])
            (root / "manifest.json").write_text(json.dumps(record))
            self.assertEqual(
                build(root, [(PROCESS, ".")])["collections"][PROCESS][0]["state"], "privacy_hold"
            )
