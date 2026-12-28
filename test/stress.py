"""Repeatable local throughput and completeness test. Requires about 300 MiB free."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def benchmark():
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "input"
        src.mkdir()
        index = Path(tmp) / "result.sqlite"
        for i in range(2000):
            (src/f"item{i}.md").write_text(f"archive {i} ABC-{i}")
        markers = {"BEGIN_SENTINEL", "MIDDLE_SENTINEL", "END_SENTINEL"}
        with (src/"huge.txt").open("w") as stream:
            stream.write("BEGIN_SENTINEL\n")
            chunk = "0123456789 abcdefghijklmnopqrst\n" * 32768
            for i in range(64):
                stream.write(chunk)
                if i == 32:
                    stream.write("MIDDLE_SENTINEL\n")
            stream.write("END_SENTINEL\n")
        scan = [sys.executable, ROOT/"scan.py", "--db", index]
        for label, args in [("initial",[src,"--jobs","3"]), ("reuse",[src,"--jobs","3"]), ("audit",["--audit"])]:
            start = time.monotonic()
            result = json.loads(subprocess.check_output(scan+args, text=True))
            print(label, result, round(time.monotonic()-start,2), "seconds", flush=True)
            if label == "initial":
                assert result["files"] == 2001 and result["review"] == 0
                expected = result["records"]
            elif label == "reuse":
                assert result["reused"] == 2001 and result["records"] == expected
            else:
                assert result == {"expected":2001, "checked":2001, "failures":0}
        with subprocess.Popen(["node",ROOT/"ask.cjs","--db",index,"--dump"],stdout=subprocess.PIPE) as p:
            found = set()
            count = 0
            for line in p.stdout:
                row = json.loads(line)
                count += 1
                found.update(m for m in markers if m in row["text"])
            assert p.wait() == 0 and found == markers and count == expected
        print("Dump verified",count,"records and",len(found),"markers")


if __name__ == "__main__":
    benchmark()
