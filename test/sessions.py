"""A resumed synthetic test must not send new or modified files."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import challenge


class Sessions(unittest.TestCase):
    def test_resumption_and_tampering(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(challenge,"ROOT",Path(tmp)):
            def generate(folder):
                (folder/"source.txt").write_text("Some source")
                return 42
            with challenge.session("case1",generate,"case") as (folder,db,expected):
                self.assertEqual(expected,42)
                self.assertNotIn("oracle.json",[f.name for f in folder.iterdir()])
                with sqlite3.connect(db) as store:
                    store.execute("create table sample(x)")
                    store.execute("insert into sample values (3)")
            with challenge.session("case1",None,"case") as (folder,db,expected):
                self.assertEqual(expected,42)
                with sqlite3.connect(db) as store:
                    self.assertEqual(store.execute("select x from sample").fetchone()[0],3)
                (folder/"source.txt").write_text("Other source")
            with self.assertRaisesRegex(ValueError,"changed"):
                with challenge.session("case1",None,"case"):
                    self.fail("altered fixture accepted")

    def test_session_path_validation(self):
        for invalid in ["../x","/tmp","a/b",".",""]:
            with self.assertRaisesRegex(ValueError,"Invalid session name"):
                with challenge.session(invalid,None,"case"):
                    self.fail("invalid name accepted")


if __name__=="__main__":
    unittest.main()
