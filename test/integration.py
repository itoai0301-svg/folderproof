"""Disk-level tests against the actual command-line entry points."""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


class Integration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.folder = self.work / "source"
        self.folder.mkdir()
        self.db = self.work / "folderproof.sqlite"

    def run_tool(self, *args, code=0):
        result = subprocess.run(list(map(str,args)), cwd=self.work, capture_output=True,
                                text=True, timeout=180)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout[-1000:])
        return [json.loads(s) for s in result.stdout.splitlines()]

    def scan(self, *args, code=0):
        return self.run_tool(sys.executable, ROOT / "scan.py", self.folder, "--jobs", 2,
                             *args, code=code)[-1]

    def ask(self, *args, code=0):
        return self.run_tool("node", ROOT / "ask.cjs", *args, code=code)

    def audit(self, code=0):
        return self.run_tool(sys.executable, ROOT / "scan.py", "--audit",code=code)[-1]

    def test_incremental(self):
        for i in range(150):
            (self.folder / f"{i}.txt").write_text(f"Note {i}\r\n")
        (self.folder/"001.py").write_text("raise Exception('must never execute')\n")
        (self.folder/"rule.json").write_text('{"exception":"XZ-10 cap 9"}')
        (self.folder/"policy").write_text("Acme maps to XZ-10")
        self.assertEqual(self.scan()["files"],153)
        self.assertEqual(self.scan()["reused"],153)
        self.assertEqual(self.audit()["checked"],153)
        self.assertEqual(self.ask("Acme")[-1]["matches"],2)
        (self.folder/"rule.json").unlink()
        self.audit(2)
        self.assertEqual(self.scan()["files"],152)
        self.assertEqual(self.ask("Acme")[-1]["matches"],1)

    def test_long_unicode_and_corruption(self):
        data = "café 工程 \r\n"*100000 + "LAST"
        (self.folder/"raw").write_bytes(data.encode())
        self.scan()
        self.assertEqual("".join(x["text"] for x in self.ask("--dump")),data)
        with sqlite3.connect(self.db) as db:
            db.execute("delete from blocks where seq=1")
        self.audit(2)
        self.scan()
        self.audit()
        (self.folder/"raw").write_text("changed")
        self.audit(2)

    def test_equal_count_corruption_fails_before_output(self):
        (self.folder/"rule.txt").write_text("Policy-X cap 20. 🔎 工程\t\x7f\n")
        self.scan()
        self.assertIn("cap 20", self.ask("Policy-X")[0]["text"])
        with sqlite3.connect(self.db) as db:
            db.execute("update blocks set body=replace(body, '20','99')")
        self.assertEqual(self.ask("Policy-X",code=1), [])
        self.assertEqual(self.ask("--dump",code=1), [])
        self.audit(2)
        self.scan()
        self.assertIn("cap 20", self.ask("Policy-X")[0]["text"])
        with sqlite3.connect(self.db) as db:
            db.execute("delete from content")
        self.assertEqual(self.ask("--dump",code=1), [])

    def test_unknown_zip_and_symlink(self):
        (self.folder/"bad.bin").write_bytes(b"\0\xff")
        (self.folder/"link").symlink_to(self.folder/"bad.bin")
        with zipfile.ZipFile(self.folder/"hidden.zip","w") as z:
            z.writestr("../../not-written", "red")
            z.writestr("nested/data.txt", "blue")
        self.assertEqual(self.scan(code=2)["review"],2)
        self.assertFalse((self.work/"not-written").exists())
        self.assertEqual({x["text"] for x in self.ask("--dump")},{"red","blue"})
        self.assertEqual(len(self.ask("--inventory")),3)

    def test_spreadsheet_and_db(self):
        from openpyxl import Workbook
        book = Workbook()
        book.active["A1"] = "main"
        hidden = book.create_sheet("Special")
        hidden.sheet_state = "hidden"
        hidden["B7"] = "=4+5"
        book.save(self.folder/"sales.xlsx")
        with sqlite3.connect(self.folder/"customers.db") as db:
            db.execute('create table "Odd Name" (data text)')
            db.execute('insert into "Odd Name" values (?)',("Zebra",))
        self.assertEqual(self.scan(code=2)["review"],1)
        pages = self.ask("--dump")
        self.assertTrue(any('=4+5' in p["text"] and "Special!B7" in p["loc"] for p in pages))
        self.assertTrue(any("Zebra" in p["text"] and "row 1" in p["loc"] for p in pages))

    def test_vision(self):
        from PIL import Image, ImageDraw, ImageFont
        pic = Image.new("RGB",(600,120),"white")
        ImageDraw.Draw(pic).text((20,20),"FOLDERPROOF 123",font=ImageFont.load_default(size=42),fill="black")
        pic.save(self.folder/"diagram.png")
        pic.save(self.folder/"scan.pdf",save_all=True,append_images=[pic])
        self.assertEqual(self.scan("--vision","--ocr","eng",code=2)["review"],2)
        pages = self.ask("--dump")
        self.assertEqual(sum(r["hasImage"] for r in pages),3)
        self.assertTrue(any("123" in r["text"] and "OCR" in r["loc"] for r in pages))

    def test_incomplete_and_empty(self):
        self.assertEqual(self.scan(code=2)["files"],0)
        self.ask("Acme",code=2)
        with sqlite3.connect(self.db) as db:
            db.execute("update meta set ready=0")
        self.ask("--inventory",code=1)


if __name__ == "__main__":
    unittest.main()
