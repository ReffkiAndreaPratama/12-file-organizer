"""Tests for the file organizer.

Run: python -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import organizer  # noqa: E402

PNG_MAGIC = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPEG_MAGIC = b"\xff\xd8\xff\xe0" + b"\x00" * 24


class OrganizerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.inbox = self.root / "inbox"
        self.outbox = self.root / "sorted"
        self.inbox.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data):
        path = self.inbox / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
        return path

    # -- classification ----------------------------------------------------
    def test_magic_bytes_beat_wrong_extension(self):
        path = self.write("photo.png", JPEG_MAGIC)
        verdict = organizer.classify_file(path)
        self.assertEqual(verdict["category"], "images")
        self.assertEqual(verdict["reason"], "magic bytes")

    def test_extension_classification(self):
        cases = {
            "notes.txt": "documents",
            "slides.pptx": "presentations",
            "sheet.xlsx": "spreadsheets",
            "song.mp3": "audio",
            "clip.mp4": "video",
            "backup.zip": "archives",
            "script.py": "code",
            "mystery.xyz": "other",
        }
        for name, expected in cases.items():
            verdict = organizer.classify_file(self.write(name, b""))
            self.assertEqual(verdict["category"], expected, name)

    def test_filename_and_content_keywords(self):
        by_name = organizer.classify_file(self.write("Screenshot_2026.png", b""))
        self.assertEqual(by_name["category"], "images")
        self.assertIn("keyword", by_name["reason"])
        by_content = organizer.classify_file(self.write("scan001", "Invoice #42\nTotal due: 100"))
        self.assertEqual(by_content["category"], "documents")
        self.assertIn("content keyword", by_content["reason"])

    def test_pdf_magic(self):
        verdict = organizer.classify_file(self.write("report.bin", b"%PDF-1.7\nrest"))
        self.assertEqual(verdict["category"], "documents")

    # -- planning ------------------------------------------------------------
    def test_plan_groups_by_category_with_reasons(self):
        self.write("a.jpg", JPEG_MAGIC)
        self.write("b.pdf", b"%PDF-1.4")
        self.write("c.mp3", b"ID3\x03\x00")
        plan = organizer.build_plan(self.inbox, self.outbox)
        by_name = {Path(e["src"]).name: e for e in plan}
        self.assertTrue(by_name["a.jpg"]["dest"].endswith(str(Path("images") / "a.jpg")))
        self.assertTrue(by_name["b.pdf"]["dest"].endswith(str(Path("documents") / "b.pdf")))
        self.assertTrue(by_name["c.mp3"]["dest"].endswith(str(Path("audio") / "c.mp3")))
        self.assertTrue(all(e["reason"] for e in plan))

    def test_plan_does_not_touch_files(self):
        self.write("a.jpg", JPEG_MAGIC)
        plan = organizer.build_plan(self.inbox, self.outbox)
        self.assertTrue((self.inbox / "a.jpg").exists())
        self.assertFalse(self.outbox.exists() and list(self.outbox.rglob("*")))

    def test_conflicting_names_get_suffixed(self):
        self.write("photo.jpg", JPEG_MAGIC)
        plan = organizer.build_plan(self.inbox, self.outbox)
        organizer.apply_plan(plan, self.root / "m.json")
        # A second, incoming photo.jpg must land as photo_1.jpg.
        self.write("photo.jpg", JPEG_MAGIC)
        plan2 = organizer.build_plan(self.inbox, self.outbox)
        self.assertTrue(plan2[0]["dest"].endswith("photo_1.jpg"))

    def test_by_date_layout_and_rename_pattern(self):
        path = self.write("holiday.jpg", JPEG_MAGIC)
        import os, time
        stamp = time.mktime((2024, 5, 17, 12, 0, 0, 0, 0, -1))
        os.utime(path, (stamp, stamp))
        plan = organizer.build_plan(self.inbox, self.outbox, by_date=True, rename_pattern="{date}_{name}{ext}")
        dest = Path(plan[0]["dest"])
        self.assertEqual(dest.parent.name, "2024-05")
        self.assertEqual(dest.name, "2024-05-17_holiday.jpg")

    # -- apply + undo ----------------------------------------------------------
    def test_apply_moves_and_undo_restores(self):
        self.write("a.jpg", JPEG_MAGIC)
        self.write("b.txt", "hello")
        plan = organizer.build_plan(self.inbox, self.outbox)
        manifest_path = self.root / "manifest.json"
        organizer.apply_plan(plan, manifest_path)
        self.assertFalse((self.inbox / "a.jpg").exists())
        self.assertTrue((self.outbox / "images" / "a.jpg").exists())
        self.assertTrue((self.outbox / "documents" / "b.txt").exists())

        undone = organizer.undo_manifest(manifest_path)
        self.assertEqual(undone, 2)
        self.assertTrue((self.inbox / "a.jpg").exists())
        self.assertTrue((self.inbox / "b.txt").exists())
        self.assertFalse((self.outbox / "images" / "a.jpg").exists())

    def test_copy_mode_keeps_sources_and_undo_removes_copies(self):
        self.write("a.jpg", JPEG_MAGIC)
        plan = organizer.build_plan(self.inbox, self.outbox)
        manifest_path = self.root / "manifest.json"
        organizer.apply_plan(plan, manifest_path, copy_mode=True)
        self.assertTrue((self.inbox / "a.jpg").exists())
        self.assertTrue((self.outbox / "images" / "a.jpg").exists())
        organizer.undo_manifest(manifest_path)
        self.assertFalse((self.outbox / "images" / "a.jpg").exists())
        self.assertTrue((self.inbox / "a.jpg").exists())

    def test_scan_reports_every_file(self):
        self.write("a.jpg", JPEG_MAGIC)
        self.write("b.json", "{}")
        rows = organizer.scan_folder(self.inbox)
        self.assertEqual({r["name"] for r in rows}, {"a.jpg", "b.json"})


if __name__ == "__main__":
    unittest.main()
