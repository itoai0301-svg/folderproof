"""Index a quiescent directory. Only publish the inventory after a full walk."""
import argparse
import concurrent.futures as cf
import contextlib
import multiprocessing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile

from readers import Reader, digest, MIB, CHARS, small_text

SCHEMA = """
pragma journal_mode=wal;
pragma synchronous=full;
create table if not exists content (
 key text primary key, n integer not null, issues text not null, proof text not null
);
create table if not exists blocks (
 key text, seq integer, loc text, body text, image text,
 primary key(key,seq)
) without rowid;
create table if not exists files (
 path text primary key, stamp text, sha text, key text, issues text
);
create table if not exists meta (id integer primary key, root text, ready integer);
create table if not exists responses (key text primary key, value text not null);
"""


def fingerprint(st):
    return json.dumps([st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns])


def walk(root):
    def visit(folder):
        try:
            with os.scandir(folder) as listing:
                for entry in listing:
                    path = Path(entry.path)
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if stat.S_ISDIR(st.st_mode):
                            yield from visit(path)
                        elif stat.S_ISREG(st.st_mode):
                            yield path, fingerprint(st), None
                        else:
                            yield path, "", "symlink or special file skipped"
                    except OSError as error:
                        yield path, "", str(error)
        except OSError as error:
            yield folder, "", str(error)
    yield from visit(root)


def stage(path, stamp, tmp, options):
    """Spool blocks on disk so a worker never returns an entire document in RAM."""
    handle, output = tempfile.mkstemp(dir=tmp)
    os.close(handle)
    try:
        with tempfile.TemporaryDirectory(dir=tmp) as folder:
            local = Path(folder) / "input"
            sha = hashlib.sha256()
            with open(path, "rb", opener=lambda p, f: os.open(p, f | getattr(os,"O_NOFOLLOW",0))) as src:
                if fingerprint(os.fstat(src.fileno())) != stamp:
                    raise ValueError("source changed before open")
                with local.open("wb") as dst:
                    for block in iter(lambda: src.read(MIB), b""):
                        sha.update(block)
                        dst.write(block)
            if fingerprint(path.lstat()) != stamp:
                raise ValueError("source changed during copy")
            if sha.hexdigest() != digest(local):
                raise ValueError("snapshot failed verification")
            with open(output, "w", encoding="ascii", newline="\n") as stream:
                reader = Reader(stream, *options)
                try:
                    reader.read(local)
                except Exception as exc:
                    reader.issue(f"{type(exc).__name__}: {exc}")
                if not reader.count and local.stat().st_size:
                    reader.issue("no extracted records")
                if Path(str(path)+"-wal").exists() or Path(str(path)+"-journal").exists():
                    reader.issue("possible live SQLite database. Use a consistent backup")
            return output, sha.hexdigest(), reader.issues
    except Exception:
        Path(output).unlink(missing_ok=True)
        raise


def store(db, key, lines, issues):
    proof = hashlib.sha256()
    n = 0
    db.execute("delete from blocks where key=?", (key,))
    for n, line in enumerate(lines, 1):
        proof.update(line)
        loc, body, image = json.loads(line)
        db.execute("insert into blocks values(?,?,?,?,?)",(key,n,loc,body,image))
    db.execute("insert or replace into content values(?,?,?,?)",
               (key,n,json.dumps(issues),proof.hexdigest()))


def verify(db, key):
    row = db.execute("select n,proof from content where key=?", (key,)).fetchone()
    if not row:
        return False
    proof = hashlib.sha256()
    count = 0
    for seq, loc, body, image in db.execute(
            "select seq,loc,body,image from blocks where key=? order by seq", (key,)):
        count += 1
        if seq != count:
            return False
        proof.update((json.dumps([loc,body,image])+"\n").encode("ascii"))
    return (count,proof.hexdigest()) == row


def scan(args):
    root = args.folder.resolve(strict=True)
    database = args.db.resolve()
    if not root.is_dir() or database.is_relative_to(root):
        raise ValueError("Use a directory and put the SQLite index outside it")
    options = (args.vision, args.ocr, args.archive_mb)
    version = digest(Path(__file__).with_name("readers.py")) + json.dumps(options)
    with contextlib.closing(sqlite3.connect(database,timeout=5)) as db:
        db.executescript(SCHEMA)
        previous = db.execute("select root from meta").fetchone()
        if previous and previous[0] != str(root):
            raise ValueError("Use a separate index for each root")
        with db:
            db.execute("insert or replace into meta values(1,?,0)",(str(root),))
        db.execute("create temp table pending as select * from files where 0")
        db.execute("create unique index temp.by_path on pending(path)")
        reused = 0
        staged = 0

        def record(name, stamp, sha, key, issues):
            nonlocal staged
            staged += 1
            if staged % 128 == 0:
                db.commit()
            db.execute("insert into pending values(?,?,?,?,?)",
                       (name,stamp,sha,key,json.dumps(issues)))

        def drain(futures):
            done, _ = cf.wait(futures,return_when=cf.FIRST_COMPLETED)
            for f in done:
                name, stamp, sha, key = futures.pop(f)
                try:
                    output, actual, issues = f.result()
                except Exception as error:
                    record(name, stamp, sha, None, [str(error)])
                    continue
                if sha != actual:
                    record(name,stamp,sha,None,["changed during scan"])
                else:
                    with open(output,"rb") as lines:
                        store(db,key,lines,issues)
                        record(name,stamp,sha,key,issues)
                Path(output).unlink()

        with tempfile.TemporaryDirectory(dir=database.parent) as tmp, \
                cf.ProcessPoolExecutor(max_workers=args.jobs, mp_context=multiprocessing.get_context("spawn")) as pool:
            tasks = {}
            for path, stamp, problem in walk(root):
                name = str(path.relative_to(root))
                if problem:
                    record(name, stamp, None, None, [problem])
                    continue
                try:
                    text = None
                    if json.loads(stamp)[2] <= CHARS:
                        with open(path, "rb", opener=lambda p,f: os.open(p,f | getattr(os,"O_NOFOLLOW",0))) as src:
                            data = src.read(CHARS+1)
                        text = small_text(data)
                        if len(data) != json.loads(stamp)[2]:
                            raise RuntimeError(f"Changed size during read: {name}")
                        sha = hashlib.sha256(data).hexdigest()
                    else:
                        sha = digest(path)
                except OSError as error:
                    record(name,stamp,None,None,[str(error)])
                    continue
                key = hashlib.sha256((version+sha).encode()).hexdigest()
                hit = db.execute("select issues from content where key=?", (key,)).fetchone()
                if not args.refresh and hit and hit[0] == "[]" and verify(db,key) and not any(
                        Path(str(path)+suffix).exists() for suffix in ("-wal","-journal")):
                    reused += 1
                    record(name,stamp,sha,key,[])
                elif text is not None:
                    lines = [(json.dumps([f"char 0..{len(text)-1}",text,None])+"\n").encode("ascii")] if text else []
                    store(db,key,lines,[])
                    record(name,stamp,sha,key,[])
                else:
                    tasks[pool.submit(stage,path,stamp,tmp,options)] = (name,stamp,sha,key)
                    if len(tasks) >= args.jobs * 2:
                        drain(tasks)
            while tasks:
                drain(tasks)
        # Detect new, removed or modified sources before publishing this snapshot.
        db.execute("create temp table seen(path text primary key)")
        for path, stamp, issue in walk(root):
            name = str(path.relative_to(root))
            db.execute("insert into seen values(?)",(name,))
            old = db.execute("select stamp from pending where path=?",(name,)).fetchone()
            if old != (stamp,):
                raise RuntimeError(f"Directory changed at {name}. Retry the scan.")
        if db.execute("select path from pending except select path from seen limit 1").fetchone():
            raise RuntimeError("File disappeared. Retry the scan.")
        with db:
            db.execute("delete from files")
            db.execute("insert into files select * from pending")
            db.execute("update meta set ready=1")
        total, review, blocks = db.execute("""
          select count(*),coalesce(sum(files.issues!='[]'),0),coalesce(sum(n),0)
          from files left join content using(key)""").fetchone()
        print(json.dumps(dict(files=total,records=blocks,review=review,reused=reused)))
        return 2 if review or not total else 0


def audit(args):
    with contextlib.closing(sqlite3.connect(args.db.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("begin")
        root, ready = db.execute("select root,ready from meta").fetchone()
        if not ready or db.execute("pragma integrity_check").fetchone() != ("ok",):
            raise RuntimeError("Index incomplete or damaged")
        root = Path(root)
        failures = checked = 0
        for path, stamp, issue in walk(root):
            name = str(path.relative_to(root))
            row = db.execute("select sha,key,issues from files where path=?",(name,)).fetchone()
            if not row or issue or not row[1] or row[0] != digest(path) or not verify(db,row[1]):
                failures += 1
                print(json.dumps({"path":name,"problem":issue or "missing or changed source or index"}))
            elif row[2] != "[]":
                failures += 1
                print(json.dumps({"path":name,"review":json.loads(row[2])}))
            checked += 1
        expected = db.execute("select count(*) from files").fetchone()[0]
        print(json.dumps(dict(expected=expected,checked=checked,failures=failures)))
        return 2 if failures or checked != expected or not checked else 0


if __name__ == "__main__":
    os.umask(0o077)
    os.environ.pop("OPENAI_API_KEY", None)
    os.environ.pop("GEMINI_API_KEY", None)
    os.environ.pop("GOOGLE_API_KEY", None)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path,nargs="?")
    p.add_argument("--db",type=Path,default=Path("folderproof.sqlite"))
    p.add_argument("--jobs",type=int,default=min(os.cpu_count() or 1,4))
    p.add_argument("--archive-mb",type=int,default=512)
    p.add_argument("--vision",action="store_true",help="store local image previews for optional AI review")
    p.add_argument("--ocr",metavar="LANG",help="Tesseract language, e.g. eng")
    p.add_argument("--refresh",action="store_true")
    p.add_argument("--audit",action="store_true")
    a = p.parse_args()
    if not a.audit and not a.folder:
        p.error("folder required")
    if not 1 <= a.jobs <= 32 or a.archive_mb < 1:
        p.error("invalid jobs or archive limit")
    sys.exit(audit(a) if a.audit else scan(a))
