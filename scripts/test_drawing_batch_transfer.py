import csv
import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from drawing_batch_transfer import transfer


class TransferTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / "source"
        self.raw = self.source / "raw" / "demo" / "road.bin"
        self.norm = self.source / "normalized" / "demo" / "road.jsonl"
        for path, data in [(self.raw, b"original\x00\n"), (self.norm, b'{"id":1}\n')]:
            path.parent.mkdir(parents=True)
            path.write_bytes(data)
        self.manifest = self.norm.parent / "manifest.csv"
        self.row = {
            "raw_path": "raw/demo/road.bin",
            "normalized_path": "normalized/demo/road.jsonl",
            "raw_sha256": hashlib.sha256(self.raw.read_bytes()).hexdigest(),
            "normalized_sha256": hashlib.sha256(self.norm.read_bytes()).hexdigest(),
            "source": "fixture tổng hợp",
            "license": "CC0-1.0",
            "received_at": "2026-12-17T02:05:00+07:00",
            "transform": "synthetic",
            "records": "1",
            "status": "needs_review",
        }
        self.write_manifest()

    def write_manifest(self):
        with self.manifest.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(self.row))
            writer.writeheader()
            writer.writerow(self.row)

    def test_round_trip_and_no_overwrite(self):
        stage = self.base / "stage"
        restore = self.base / "restore"
        (self.raw.parent / "unlisted.bin").write_bytes(b"not approved")
        transfer(self.source, stage, "demo")
        transfer(stage, restore, "demo")
        self.assertEqual((restore / self.row["raw_path"]).read_bytes(), self.raw.read_bytes())
        self.assertEqual((restore / "normalized/demo/manifest.csv").read_bytes(),
                         self.manifest.read_bytes())
        self.assertFalse((stage / "raw/demo/unlisted.bin").exists())
        with self.assertRaises(FileExistsError):
            transfer(self.source, stage, "demo")

    def test_mismatch_leaves_no_output(self):
        self.raw.write_bytes(b"changed")
        dest = self.base / "dest"
        with self.assertRaises(ValueError):
            transfer(self.source, dest, "demo")
        self.assertFalse(dest.exists())

    def test_no_outside_path_or_symlink(self):
        dest = self.base / "dest"
        original = self.row["raw_path"]
        self.row["raw_path"] = "raw/demo/../road.bin"
        self.write_manifest()
        with self.assertRaises(ValueError):
            transfer(self.source, dest, "demo")
        self.row["raw_path"] = original
        self.write_manifest()
        neighbor = self.base / "neighbor"
        neighbor.write_bytes(self.raw.read_bytes())
        self.raw.unlink()
        self.raw.symlink_to(neighbor)
        with self.assertRaises(ValueError):
            transfer(self.source, dest, "demo")

    def test_missing_license_rejected(self):
        self.row["license"] = ""
        self.write_manifest()
        with self.assertRaises(ValueError):
            transfer(self.source, self.base / "dest", "demo")
