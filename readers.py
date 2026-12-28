"""Read local snapshots. Never launch a program supplied by an input file."""
import base64
import codecs
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import zipfile
from pathlib import Path

CHARS = 6000
MIB = 1024 * 1024
BINARY_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1a\x1c-\x1f]")


def small_text(data):
    """Only take the fast path for an unambiguous single UTF-8 text block."""
    if len(data) > CHARS or data.startswith((b"PK", b"%PDF-", b"GIF8", b"RIFF")):
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if BINARY_CONTROL.search(text) or text.encode("utf-8") != data:
        return None
    return text



def digest(path):
    h = hashlib.sha256()
    with open(path, "rb", opener=lambda p, f: os.open(p, f | getattr(os, "O_NOFOLLOW", 0))) as stream:
        for block in iter(lambda: stream.read(MIB), b""):
            h.update(block)
    return h.hexdigest()


class Reader:
    def __init__(self, out, vision, ocr, max_archive_mb):
        self.out, self.vision, self.ocr = out, vision, ocr
        self.remaining = max_archive_mb * MIB
        self.members = 0
        self.prefix = ""
        self.issues = []
        self.count = 0

    def issue(self, reason):
        self.issues.append(self.prefix + str(reason)[:500])

    def emit(self, loc, text, image=None):
        for i in range(0, max(len(text), 1), CHARS):
            suffix = f" char {i}" if len(text) > CHARS else ""
            data = [self.prefix + loc + suffix, text[i:i+CHARS], image if i == 0 else None]
            self.out.write(json.dumps(data) + "\n")
            self.count += 1

    def text(self, path, head):
        encoding = "utf-8"
        for mark, name in [(codecs.BOM_UTF32_BE, "utf-32-be"), (codecs.BOM_UTF32_LE, "utf-32-le"),
                           (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be")]:
            if head.startswith(mark):
                encoding = name
                break
        decoded = hashlib.sha256()
        with path.open(encoding=encoding, newline="", errors="strict") as stream:
            offset = 0
            while data := stream.read(CHARS):
                if BINARY_CONTROL.search(data):
                    raise ValueError("binary or unsupported encoding")
                decoded.update(data.encode(encoding))
                self.emit(f"char {offset}..{offset+len(data)-1}", data)
                offset += len(data)
        if decoded.hexdigest() != digest(path):
            raise ValueError("text round trip failed")

    def visual(self, picture, loc, native=""):
        from PIL import ImageOps
        picture = ImageOps.exif_transpose(picture)
        picture.thumbnail((2400, 2400))
        if "A" in picture.getbands() or "transparency" in picture.info:
            from PIL import Image
            background = Image.new("RGB", picture.size, "white")
            layer = picture.convert("RGBA")
            background.paste(layer, mask=layer.getchannel("A"))
            picture = background
        with tempfile.TemporaryDirectory() as folder:
            png = Path(folder) / "page.png"
            picture.convert("RGB").save(png)
            ocr_text = ""
            if self.ocr:
                try:
                    ocr_text = command("tesseract", png, "stdout", "-l", self.ocr)
                except Exception as exc:
                    self.issue(f"{loc} OCR: {exc}")
            if ocr_text.strip():
                self.emit(loc + " OCR", ocr_text)
                if native.strip() and re.findall(r"\d+", native) != re.findall(r"\d+", ocr_text):
                    self.issue(loc + " OCR/native number mismatch")
            elif not native.strip():
                self.issue(loc + " no machine-readable text")
            if self.vision:
                self.emit(loc + " preview", "", base64.b64encode(png.read_bytes()).decode())
        self.issue(loc + " visual content requires inspection")

    def image(self, path):
        from PIL import Image
        with Image.open(path) as img:
            for i in range(getattr(img, "n_frames", 1)):
                img.seek(i)
                self.visual(img, f"frame {i+1}")

    def pdf(self, path):
        info = command("pdfinfo", path)
        match = re.search(r"^Pages:\s+(\d+)", info, re.M)
        if not match or not int(match[1]):
            raise ValueError("unknown page count")
        self.emit("PDF metadata", info)
        self.issue("PDF attachments, annotations, layout and reading order require inspection")
        for i in range(1, int(match[1])+1):
            loc = f"page {i}"
            native = ""
            try:
                native = command("pdftotext", "-layout", "-enc", "UTF-8", "-f", i, "-l", i, path, "-")
                self.emit(loc, native)
            except Exception as exc:
                self.issue(f"{loc}: {exc}")
            if self.ocr or self.vision or not native.strip():
                try:
                    from PIL import Image
                    with tempfile.TemporaryDirectory() as tmp:
                        stem = Path(tmp) / "render"
                        command("pdftoppm", "-singlefile", "-scale-to", 2400, "-png",
                                "-f", i, "-l", i, path, stem)
                        with Image.open(stem.with_suffix(".png")) as img:
                            self.visual(img, loc, native)
                except Exception as exc:
                    self.issue(f"{loc} render: {exc}")

    def database(self, path):
        db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            db.execute("pragma trusted_schema=off")
            db.execute("pragma query_only=on")
            if db.execute("pragma quick_check").fetchone() != ("ok",):
                self.issue("SQLite quick_check failed")
            for name, kind, sql in db.execute("select name,type,sql from sqlite_master order by name"):
                self.emit("schema " + name, sql or name)
                if kind != "table":
                    continue
                if re.match(r"create\s+virtual", sql or "", re.I):
                    self.issue(name + " virtual table")
                    continue
                table = '"' + name.replace('"', '""') + '"'
                try:
                    expected = db.execute("select count(*) from " + table).fetchone()[0]
                    cursor = db.execute("select * from " + table)
                    columns = [x[0] for x in cursor.description]
                    count = 0
                    blobs = False
                    for count, row in enumerate(cursor, 1):
                        if any(isinstance(x, bytes) for x in row):
                            blobs = True
                        self.emit(f"{name} row {count}", json.dumps(dict(zip(columns, row)),
                                  ensure_ascii=False, default=lambda b: {"base64": base64.b64encode(b).decode()}))
                    if count != expected:
                        self.issue(name + " count mismatch")
                    if blobs:
                        self.issue(name + " blobs preserved but uninterpreted")
                except sqlite3.Error as exc:
                    self.issue(name + " " + str(exc))
        finally:
            db.close()

    def workbook(self, path):
        import openpyxl
        with path.open("rb") as a, path.open("rb") as b:
            source = openpyxl.load_workbook(a, read_only=True, data_only=False, keep_links=False)
            values = openpyxl.load_workbook(b, read_only=True, data_only=True, keep_links=False)
            try:
                for sheet in source.worksheets:
                    title = sheet.title
                    self.emit("worksheet", json.dumps([title, sheet.sheet_state]))
                    cached = values[title]
                    sheet.reset_dimensions()
                    cached.reset_dimensions()
                    for raw, calculated in zip(sheet.rows, cached.rows, strict=True):
                        line = {}
                        for cell, value in zip(raw, calculated, strict=True):
                            if cell.value is None:
                                continue
                            line[cell.coordinate] = ({"formula":str(cell.value), "cached":value.value}
                                if cell.data_type == "f" else cell.value)
                        if line:
                            self.emit(f"{title}!{next(iter(line))}", json.dumps(line, default=str, ensure_ascii=False))
            finally:
                source.close()
                values.close()
        self.issue("inspect workbook formatting, charts, external links and formula caches")

    def archive(self, path, depth):
        if depth >= 5:
            raise ValueError("archive nesting limit")
        from defusedxml import ElementTree
        with zipfile.ZipFile(path) as z:
            entries = z.infolist()
            self.members += len(entries)
            self.remaining -= sum(x.file_size for x in entries)
            if self.members > 50000 or self.remaining < 0:
                raise ValueError("archive expansion limit")
            names = set(z.namelist())
            excel = "xl/workbook.xml" in names
            office = excel or "word/document.xml" in names or "ppt/presentation.xml" in names
            if excel:
                try:
                    self.workbook(path)
                except Exception as exc:
                    self.issue(f"workbook: {exc}")
            if office:
                self.issue("Office layout and embedded objects require inspection")
            for index, entry in enumerate(entries):
                if entry.is_dir():
                    continue
                prev = self.prefix
                self.prefix += f"{entry.filename} [{index}] / "
                try:
                    with tempfile.TemporaryDirectory() as tmp:
                        item = Path(tmp) / "member"
                        with z.open(entry) as src, item.open("wb") as dst:
                            while block := src.read(MIB):
                                dst.write(block)
                        if item.stat().st_size != entry.file_size:
                            raise ValueError("member size mismatch")
                        if office and entry.filename.endswith((".xml",".rels")):
                            parts = []
                            for _, elem in ElementTree.iterparse(item,events=("end",)):
                                if elem.text:
                                    parts.append(elem.text)
                                if elem.tail:
                                    parts.append(elem.tail)
                                if len(parts) >= 128:
                                    self.emit("XML text", "\n".join(parts))
                                    parts.clear()
                                elem.clear()
                            if parts:
                                self.emit("XML text", "\n".join(parts))
                        else:
                            self.read(item, depth+1)
                except Exception as exc:
                    self.issue(exc)
                finally:
                    self.prefix = prev

    def read(self, path, depth=0):
        with path.open("rb") as stream:
            head = stream.read(4096)
        if not head:
            return
        if head.startswith(b"SQLite format 3\0"):
            self.database(path)
        elif head.startswith(b"%PDF-"):
            self.pdf(path)
        elif head.startswith(b"PK") and zipfile.is_zipfile(path):
            self.archive(path,depth)
        elif head.startswith((b"\x89PNG", b"\xff\xd8", b"GIF8", b"II*\0", b"MM\0*")) or (head.startswith(b"BM") and b"\0" in head[:16]) or (head.startswith(b"RIFF") and head[8:12] == b"WEBP"):
            self.image(path)
        elif head.startswith(b"PK\x03\x04"):
            raise ValueError("damaged ZIP")
        else:
            self.text(path, head)


def command(*args):
    result = subprocess.run(list(map(str,args)),capture_output=True,timeout=90,
                            env={**os.environ, "LC_ALL":"C", "OMP_THREAD_LIMIT":"1"})
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace")[:300] or f"{args[0]} failed")
    return result.stdout.decode("utf-8")
