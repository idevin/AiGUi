"""Local document text extraction for AiGUi chat attachments and the Translator.

Reads PDF, Office (docx/xlsx/pptx and legacy doc/xls/ppt), OpenDocument,
e-books (epub, fb2), RTF, HTML/XML, e-mail, subtitles and any plain-text or
code file, with encoding detection. Uses only the Python standard library
plus external tools when they are installed (pdftotext, catdoc, LibreOffice).
"""
from __future__ import annotations

import codecs
import email
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from email import policy
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

PDF_EXTS = {".pdf"}
OOXML_EXTS = {".docx", ".docm", ".dotx", ".xlsx", ".xlsm", ".xltx", ".pptx", ".pptm", ".ppsx", ".potx"}
ODF_EXTS = {".odt", ".ods", ".odp", ".ott", ".ots", ".otp", ".fodt", ".fods", ".fodp"}
EBOOK_EXTS = {".epub", ".fb2"}
LEGACY_OFFICE_EXTS = {".doc", ".dot", ".xls", ".xlt", ".ppt", ".pps", ".pot"}
RTF_EXTS = {".rtf"}
MARKUP_EXTS = {".html", ".htm", ".xhtml", ".xml"}
EMAIL_EXTS = {".eml", ".mbox"}
SUBTITLE_EXTS = {".srt", ".vtt", ".ass", ".ssa", ".sub"}

# Binary container formats: a translation is saved as <stem>.<lang>.txt, never with these extensions.
CONTAINER_EXTS = (PDF_EXTS | OOXML_EXTS | ODF_EXTS | EBOOK_EXTS | LEGACY_OFFICE_EXTS | RTF_EXTS)

DOCUMENT_EXTS = (CONTAINER_EXTS | MARKUP_EXTS | EMAIL_EXTS | SUBTITLE_EXTS) - MARKUP_EXTS

MAX_FILE_BYTES = 200 * 1024 * 1024
TOOL_TIMEOUT = 60


class DocReadError(Exception):
    """The file cannot be read as text (unsupported or broken)."""


# ---------------------------------------------------------------- encoding

def decode_bytes(data: bytes) -> str:
    if data.startswith(codecs.BOM_UTF8):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith(codecs.BOM_UTF32_LE) or data.startswith(codecs.BOM_UTF32_BE):
        return data.decode("utf-32", errors="replace")
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        return data.decode("utf-16", errors="replace")
    # UTF-16 without BOM: many NUL bytes in one parity
    sample = data[:4096]
    if sample and sample.count(b"\x00") > len(sample) // 4:
        even = sample[0::2].count(0)
        odd = sample[1::2].count(0)
        try:
            return data.decode("utf-16-le" if odd > even else "utf-16-be")
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    enc = _guess_legacy_encoding(data)
    for cand in ([enc] if enc else []) + ["cp1251", "koi8-r", "cp1252"]:
        try:
            return data.decode(cand)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("latin-1", errors="replace")


_RU_BIGRAMS = ("ст", "но", "то", "на", "ен", "ов", "ни", "ра", "ко", "ро", "го", "пр", "по", "ос", "ет",
               "ре", "не", "ал", "ли", "ор", "ть", "ер", "ол", "ан", "ри", "та", "ел", "от", "ка", "за",
               "во", "ой", "ом", "ла", "ес", "те", "де", "ве", "од", "ск", "ит", "ль", "ия", "ый")


def _text_score(text: str, enc: str) -> float:
    """Higher is better: natural words and punctuation good, mixed case, mixed scripts and symbols bad."""
    score = 0.0
    for ch in text:
        o = ord(ch)
        if ch.isalpha() or ch.isdigit() or ch in " \n\t.,;:!?-()\"'/":
            score += 1.0
        elif ch in "\u2014\u2013\u00ab\u00bb\u2026\u2116\u201c\u201d\u2018\u2019\u20ac":
            score += 0.5
        elif o < 32 or 0x2500 <= o <= 0x259F or 0xE000 <= o <= 0xF8FF or not ch.isprintable():
            score -= 3.0
        else:
            score -= 0.5
    low = text.lower()
    cyr_all = sum(1 for ch in low if "\u0400" <= ch <= "\u04ff")
    if cyr_all >= 3:
        # frequent Russian letter pairs; a wrong Cyrillic code page rarely produces them
        score += 0.6 * sum(low.count(b) for b in _RU_BIGRAMS)
    for word in re.findall(r"[^\W\d_]+", text):
        cyr = sum(1 for ch in word if "\u0400" <= ch <= "\u04ff")
        lat = sum(1 for ch in word if ch.isascii() or "\u00c0" <= ch <= "\u024f")
        if cyr and lat:
            score -= 2.0 * min(cyr, lat)  # Latin and Cyrillic mixed inside one word
        # lower-case letter followed by upper-case inside a word (wrong Cyrillic code page)
        score -= 2.0 * sum(1 for x, y in zip(word, word[1:]) if x.islower() and y.isupper())
        if cyr and not lat:
            rare = sum(1 for ch in word if ch.lower() not in "оеаинтсрвлкмдпуяыьгзбчйхжшюцщэфъёіїєґ")
            score -= 1.5 * rare
    return score


def _guess_legacy_encoding(data: bytes):
    best, best_score = None, None
    sample = data[:200_000]
    # fixed preference order; ties keep the earlier, more common encoding
    for enc in ("cp1251", "cp1252", "koi8-r", "cp866", "koi8-u"):
        try:
            text = sample.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        sc = _text_score(text, enc)
        if best_score is None or sc > best_score + 1e-9:
            best, best_score = enc, sc
    return best


def is_binary_data(data: bytes) -> bool:
    sample = data[:8192]
    if not sample:
        return False
    if sample.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE, codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return False
    if b"\x00" in sample:
        # UTF-16 text has NULs; check parity pattern
        if sample.count(b"\x00") > len(sample) // 4:
            return False
        return True
    ctrl = sum(1 for b in sample if b < 9 or 13 < b < 32)
    return ctrl > len(sample) * 0.05


# ---------------------------------------------------------------- helpers

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _run(cmd, timeout=TOOL_TIMEOUT) -> bytes:
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise DocReadError(f"{Path(cmd[0]).name} failed: {e}")
    return p.stdout


def _zip_xml(z: zipfile.ZipFile, name: str):
    try:
        data = z.read(name)
    except KeyError:
        return None
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None


# ---------------------------------------------------------------- PDF

def _pdf_text(path: Path) -> str:
    pages = []
    if shutil.which("pdftotext"):
        out = _run(["pdftotext", "-enc", "UTF-8", "-layout", str(path), "-"])
        pages = out.decode("utf-8", errors="replace").split("\f")
    if not any(p.strip() for p in pages):
        try:
            import pypdf  # optional fallback
            reader = pypdf.PdfReader(str(path))
            pages = [(pg.extract_text() or "") for pg in reader.pages]
        except Exception:
            pass
    pages = [p for p in pages]
    while pages and not pages[-1].strip():
        pages.pop()
    multi = len([p for p in pages if p.strip()]) > 1
    parts = []
    for i, p in enumerate(pages, 1):
        if not p.strip():
            continue
        parts.append((f"[Page {i}]\n" if multi else "") + p.strip())
    text = "\n\n".join(parts)
    if not text.strip():
        ocr = _pdf_ocr(path)
        if ocr.strip():
            return ocr
        raise DocReadError("This PDF has no text layer (it looks scanned or image-only)"
                           + ("" if shutil.which("tesseract") else "; OCR needs tesseract-ocr, which is not installed") + ".")
    return text


def _pdf_ocr(path: Path, max_pages: int = 30) -> str:
    if not (shutil.which("tesseract") and shutil.which("pdftoppm")):
        return ""
    langs = _run(["tesseract", "--list-langs"]).decode("utf-8", errors="replace")
    lang = "+".join(l for l in ("eng", "rus") if l in langs.split()) or "eng"
    out = []
    with tempfile.TemporaryDirectory(prefix="aigui-ocr-") as td:
        _run(["pdftoppm", "-r", "200", "-png", "-l", str(max_pages), str(path), os.path.join(td, "p")], timeout=300)
        for img in sorted(Path(td).glob("p*.png")):
            out.append(_run(["tesseract", str(img), "-", "-l", lang], timeout=120).decode("utf-8", errors="replace"))
    return "\n\n".join(o.strip() for o in out if o.strip())


# ---------------------------------------------------------------- Office Open XML

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_block_text(el) -> str:
    buf = []
    for node in el.iter():
        t = node.tag
        if t == _W + "t":
            buf.append(node.text or "")
        elif t == _W + "tab":
            buf.append("\t")
        elif t in (_W + "br", _W + "cr"):
            buf.append("\n")
        elif t == _W + "noBreakHyphen":
            buf.append("-")
    return "".join(buf)


def _docx_walk(el, out):
    for child in el:
        t = child.tag
        if t == _W + "p":
            out.append(_docx_block_text(child))
        elif t == _W + "tbl":
            for row in child.iter(_W + "tr"):
                cells = []
                for tc in row.findall(_W + "tc"):
                    lines = []
                    _docx_walk(tc, lines)
                    cells.append(" ".join(l.strip() for l in lines if l.strip()))
                out.append("\t".join(cells))
            out.append("")
        elif t in (_W + "sdt", _W + "sdtContent", _W + "customXml", _W + "ins"):
            _docx_walk(child, out)


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        root = _zip_xml(z, "word/document.xml")
        if root is None:
            raise DocReadError("Not a valid Word document.")
        body = root.find(_W + "body")
        out = []
        _docx_walk(body if body is not None else root, out)
        notes = []
        for part, label in (("word/footnotes.xml", "Footnotes"), ("word/endnotes.xml", "Endnotes")):
            r = _zip_xml(z, part)
            if r is not None:
                lines = []
                _docx_walk(r, lines)
                lines = [l for l in lines if l.strip()]
                if lines:
                    notes.append(f"[{label}]\n" + "\n".join(lines))
    return "\n".join(out + ([""] + notes if notes else []))


_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _xlsx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        shared = []
        ss = _zip_xml(z, "xl/sharedStrings.xml")
        if ss is not None:
            for si in ss.findall(_S + "si"):
                shared.append("".join(t.text or "" for t in si.iter(_S + "t")))
        wb = _zip_xml(z, "xl/workbook.xml")
        rels = _zip_xml(z, "xl/_rels/workbook.xml.rels")
        rel_target = {}
        if rels is not None:
            for r in rels:
                tgt = r.get("Target", "")
                tgt = tgt.lstrip("/") if tgt.startswith("/") else "xl/" + tgt
                rel_target[r.get("Id")] = os.path.normpath(tgt)
        sheets = []
        if wb is not None:
            for s in wb.iter(_S + "sheet"):
                rid = s.get(_R + "id")
                sheets.append((s.get("name") or "Sheet", rel_target.get(rid)))
        if not sheets:
            sheets = [(Path(n).stem, n) for n in sorted(z.namelist()) if n.startswith("xl/worksheets/sheet")]
        out = []
        for name, target in sheets:
            root = _zip_xml(z, target) if target else None
            if root is None:
                continue
            out.append(f"[Sheet: {name}]")
            for row in root.iter(_S + "row"):
                cells = []
                for c in row.findall(_S + "c"):
                    t = c.get("t")
                    v = c.find(_S + "v")
                    if t == "s" and v is not None:
                        try:
                            val = shared[int(v.text or "0")]
                        except (ValueError, IndexError):
                            val = ""
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(_S + "t"))
                    elif t == "b" and v is not None:
                        val = "TRUE" if v.text == "1" else "FALSE"
                    else:
                        val = v.text if v is not None and v.text is not None else ""
                    cells.append(val)
                while cells and cells[-1] == "":
                    cells.pop()
                if cells:
                    out.append("\t".join(cells))
            out.append("")
    return "\n".join(out)


_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _pptx_slide_text(root) -> list:
    lines = []
    for p in root.iter(_A + "p"):
        s = "".join((n.text or "") if n.tag == _A + "t" else ("\t" if n.tag == _A + "tab" else "")
                    for n in p.iter())
        if s.strip():
            lines.append(s)
    return lines


def _pptx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()

        def num(n):
            m = re.search(r"(\d+)\.xml$", n)
            return int(m.group(1)) if m else 0
        slides = sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=num)
        out = []
        for i, n in enumerate(slides, 1):
            root = _zip_xml(z, n)
            if root is None:
                continue
            out.append(f"[Slide {i}]")
            out.extend(_pptx_slide_text(root))
            rels = _zip_xml(z, f"ppt/slides/_rels/{Path(n).name}.rels")
            if rels is not None:
                for r in rels:
                    if (r.get("Type") or "").endswith("/notesSlide"):
                        tgt = os.path.normpath("ppt/slides/" + r.get("Target", ""))
                        nr = _zip_xml(z, tgt)
                        if nr is not None:
                            notes = _pptx_slide_text(nr)
                            notes = [x for x in notes if not x.strip().isdigit()]
                            if notes:
                                out.append("[Notes] " + "\n".join(notes))
            out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- OpenDocument

def _odf_inline(el) -> str:
    buf = [el.text or ""]
    for ch in el:
        t = _local(ch.tag)
        if t == "s":
            try:
                buf.append(" " * int(ch.get("{urn:oasis:names:tc:opendocument:xmlns:text:1.0}c", "1")))
            except ValueError:
                buf.append(" ")
        elif t == "tab":
            buf.append("\t")
        elif t == "line-break":
            buf.append("\n")
        elif t == "note":
            pass
        else:
            buf.append(_odf_inline(ch))
        buf.append(ch.tail or "")
    return "".join(buf)


def _odf_walk(el, out, sheet=None):
    for ch in el:
        t = _local(ch.tag)
        if t in ("p", "h"):
            out.append(_odf_inline(ch))
        elif t == "table":
            name = ch.get("{urn:oasis:names:tc:opendocument:xmlns:table:1.0}name")
            if sheet:
                out.append(f"[Sheet: {name}]" if name else "")
            _odf_walk(ch, out, sheet)
            out.append("")
        elif t == "table-row":
            cells = []
            rep_rows = ch.get("{urn:oasis:names:tc:opendocument:xmlns:table:1.0}number-rows-repeated", "1")
            for tc in ch:
                if _local(tc.tag) != "table-cell":
                    continue
                lines = []
                _odf_walk(tc, lines)
                val = " ".join(l.strip() for l in lines if l.strip())
                try:
                    rep = min(int(tc.get("{urn:oasis:names:tc:opendocument:xmlns:table:1.0}number-columns-repeated", "1")), 50)
                except ValueError:
                    rep = 1
                cells.extend([val] * (rep if val else 1))
            while cells and not cells[-1]:
                cells.pop()
            if cells:
                try:
                    rr = min(int(rep_rows), 20)
                except ValueError:
                    rr = 1
                out.extend(["\t".join(cells)] * rr)
        elif t in ("tracked-changes", "annotation"):
            continue
        else:
            _odf_walk(ch, out, sheet)


def _odt_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        root = _zip_xml(z, "content.xml")
    if root is None:
        raise DocReadError("Not a valid OpenDocument file.")
    body = next((e for e in root.iter() if _local(e.tag) == "body"), root)
    is_sheet = path.suffix.lower() in (".ods", ".ots", ".fods")
    is_slides = path.suffix.lower() in (".odp", ".otp", ".fodp")
    out = []
    if is_slides:
        pages = [e for e in body.iter() if _local(e.tag) == "page"]
        for i, pg in enumerate(pages, 1):
            out.append(f"[Slide {i}]")
            _odf_walk(pg, out)
            out.append("")
    else:
        _odf_walk(body, out, sheet=is_sheet)
    return "\n".join(out)


def _fodt_text(path: Path) -> str:
    root = ET.fromstring(path.read_bytes())
    body = next((e for e in root.iter() if _local(e.tag) == "body"), root)
    out = []
    _odf_walk(body, out, sheet=path.suffix.lower() == ".fods")
    return "\n".join(out)


# ---------------------------------------------------------------- e-books

class _HtmlText(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article",
             "header", "footer", "blockquote", "pre", "table", "ul", "ol", "hr", "dl", "dt", "dd", "title"}
    SKIP = {"script", "style", "noscript", "svg", "head", "template"}

    def __init__(self, keep_title=False):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0
        self.keep_title = keep_title
        self.in_title = False
        self.title = ""

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag in self.SKIP and not (tag == "head" and self.keep_title):
            self.skip += 1
        if tag == "head" and self.keep_title:
            pass
        if tag in self.BLOCK or tag in ("td", "th"):
            self.parts.append("\n" if tag not in ("td", "th") else "\t")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in self.SKIP and not (tag == "head" and self.keep_title):
            self.skip = max(0, self.skip - 1)
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
            if not self.keep_title:
                return
        if self.skip and not self.in_title:
            return
        if self.skip and self.in_title and not self.keep_title:
            return
        self.parts.append(data)

    def text(self):
        return "".join(self.parts)


def html_to_text(markup: str, keep_title=False) -> str:
    p = _HtmlText(keep_title)
    try:
        p.feed(markup)
        p.close()
    except Exception:
        return re.sub(r"<[^>]+>", " ", markup)
    t = p.text()
    if keep_title and p.title.strip() and p.title.strip() not in t:
        t = p.title.strip() + "\n\n" + t
    return t


def _markup_text(path: Path) -> str:
    raw = path.read_bytes()
    s = decode_bytes(raw)
    if path.suffix.lower() == ".xml" and "<html" not in s[:2000].lower():
        # generic XML (also FictionBook saved as .xml)
        if "<FictionBook" in s[:2000]:
            return _fb2_root_text(ET.fromstring(raw))
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            return s
        lines = []

        def walk(el, depth):
            txt = (el.text or "").strip()
            attrs = " ".join(f'{k}="{v}"' for k, v in el.attrib.items())
            label = _local(el.tag) + (f" {attrs}" if attrs else "")
            lines.append("  " * depth + label + (f": {txt}" if txt else ""))
            for ch in el:
                walk(ch, depth + 1)
        walk(root, 0)
        return "\n".join(lines)
    return html_to_text(s, keep_title=True)


def _epub_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        container = _zip_xml(z, "META-INF/container.xml")
        opf_path = None
        if container is not None:
            for rf in container.iter():
                if _local(rf.tag) == "rootfile":
                    opf_path = rf.get("full-path")
                    break
        if not opf_path:
            opf_path = next((n for n in z.namelist() if n.endswith(".opf")), None)
        order = []
        if opf_path:
            opf = _zip_xml(z, opf_path)
            base = os.path.dirname(opf_path)
            if opf is not None:
                manifest = {}
                for it in opf.iter():
                    if _local(it.tag) == "item":
                        manifest[it.get("id")] = it.get("href")
                for ir in opf.iter():
                    if _local(ir.tag) == "itemref":
                        href = manifest.get(ir.get("idref"))
                        if href:
                            order.append(os.path.normpath(os.path.join(base, href.split("#")[0])))
        if not order:
            order = sorted(n for n in z.namelist() if n.lower().endswith((".xhtml", ".html", ".htm")))
        out = []
        for n in order:
            try:
                data = z.read(n)
            except KeyError:
                continue
            t = html_to_text(decode_bytes(data)).strip()
            if t:
                out.append(t)
    return "\n\n".join(out)


def _fb2_root_text(root) -> str:
    out = []
    title = next((e for e in root.iter() if _local(e.tag) == "book-title"), None)
    if title is not None and (title.text or "").strip():
        out.append(title.text.strip() + "\n")
    for body in (e for e in root if _local(e.tag) == "body"):
        for el in body.iter():
            t = _local(el.tag)
            if t in ("p", "v", "subtitle", "text-author"):
                s = "".join(el.itertext()).strip()
                if s:
                    out.append(s)
            elif t == "empty-line":
                out.append("")
    return "\n".join(out)


def _fb2_text(path: Path) -> str:
    data = path.read_bytes()
    if data[:2] == b"PK":
        with zipfile.ZipFile(path) as z:
            inner = next((n for n in z.namelist() if n.lower().endswith(".fb2")), None)
            if not inner:
                raise DocReadError("The archive has no .fb2 file.")
            data = z.read(inner)
    m = re.search(rb'encoding=["\']([\w-]+)["\']', data[:200])
    try:
        s = data.decode(m.group(1).decode() if m else "utf-8")
    except (UnicodeDecodeError, LookupError):
        s = decode_bytes(data)
    s = re.sub(r"<\?xml[^>]*\?>", "", s, count=1)
    return _fb2_root_text(ET.fromstring(s.encode("utf-8")))


# ---------------------------------------------------------------- legacy Office

def _libreoffice_text(path: Path) -> str:
    soffice = shutil.which("libreoffice") or shutil.which("soffice")
    if not soffice:
        raise DocReadError("Reading this format needs catdoc or LibreOffice.")
    ext = path.suffix.lower()
    with tempfile.TemporaryDirectory(prefix="aigui-lo-") as td:
        profile = Path(td) / "profile"
        env = f"-env:UserInstallation={profile.as_uri()}"
        if ext in (".ppt", ".pps", ".pot", ".odp"):
            # Impress has no plain-text export: convert to PDF, then read the PDF text
            _run([soffice, env, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", td, str(path)], timeout=120)
            pdfs = list(Path(td).glob("*.pdf"))
            if not pdfs:
                raise DocReadError("LibreOffice could not convert this file.")
            return _pdf_text(pdfs[0])
        filt = "txt:Text (encoded):UTF8" if ext in (".doc", ".dot", ".rtf") else "txt:Text"
        _run([soffice, env, "--headless", "--norestore", "--convert-to", filt, "--outdir", td, str(path)], timeout=120)
        outs = [p for p in Path(td).glob("*.txt")]
        if not outs and ext in (".xls", ".xlt"):
            _run([soffice, env, "--headless", "--norestore", "--convert-to", "csv", "--outdir", td, str(path)], timeout=120)
            outs = list(Path(td).glob("*.csv"))
        if not outs:
            raise DocReadError("LibreOffice could not convert this file.")
        return decode_bytes(outs[0].read_bytes())


def _legacy_text(path: Path) -> str:
    ext = path.suffix.lower()
    tool = {".doc": "catdoc", ".dot": "catdoc", ".xls": "xls2csv", ".xlt": "xls2csv",
            ".ppt": "catppt", ".pps": "catppt", ".pot": "catppt"}.get(ext)
    if tool and shutil.which(tool):
        out = _run([tool, "-d", "utf-8", str(path)])
        if out.strip():
            return out.decode("utf-8", errors="replace").replace("\f", "\n\n")
    return _libreoffice_text(path)


# ---------------------------------------------------------------- RTF

_RTF_DEST_SKIP = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer",
                  "headerl", "headerr", "headerf", "footerl", "footerr", "footerf", "footnote",
                  "generator", "listtable", "listoverridetable", "revtbl", "rsidtbl", "themedata",
                  "colorschememapping", "datastore", "latentstyles", "xmlnstbl", "filetbl", "mmathPr",
                  "fldinst", "panose", "bkmkstart", "bkmkend", "upr", "falt", "nonshppict", "shpinst",
                  "pgptbl", "protusertbl", "userprops", "wgrffmtfilter", "atrfstart", "atrfend",
                  "aftnsep", "aftnsepc", "ftnsep", "ftnsepc", "nesttableprops", "背景"}
_RTF_SPECIAL = {"par": "\n", "line": "\n", "sect": "\n", "page": "\n", "tab": "\t", "cell": "\t", "row": "\n",
                "nestcell": "\t", "nestrow": "\n", "emdash": "\u2014", "endash": "\u2013",
                "lquote": "\u2018", "rquote": "\u2019", "ldblquote": "\u201c", "rdblquote": "\u201d",
                "bullet": "\u2022", "~": "\u00a0", "-": "", "_": "\u2011", "emspace": " ", "enspace": " "}
_RTF_CODEPAGES = {0: "cp1252", 437: "cp437", 850: "cp850", 866: "cp866", 874: "cp874", 932: "cp932",
                  936: "cp936", 949: "cp949", 950: "cp950", 1250: "cp1250", 1251: "cp1251", 1252: "cp1252",
                  1253: "cp1253", 1254: "cp1254", 1255: "cp1255", 1256: "cp1256", 1257: "cp1257",
                  1258: "cp1258", 10000: "mac_roman", 20866: "koi8-r", 21866: "koi8-u", 28595: "iso8859-5"}


def rtf_to_text(data: bytes) -> str:
    s = data.decode("latin-1")
    n = len(s)
    i = 0
    out = []
    # stack of (skip_destination, uc, codepage)
    stack = []
    skip, uc, cp = False, 1, "cp1252"
    hexbuf = bytearray()
    skip_chars = 0

    def flush_hex():
        nonlocal hexbuf, skip_chars
        if hexbuf:
            if not skip:
                if skip_chars:
                    skip_chars = 0
                else:
                    try:
                        out.append(bytes(hexbuf).decode(cp))
                    except (UnicodeDecodeError, LookupError):
                        out.append(bytes(hexbuf).decode("cp1252", errors="replace"))
            hexbuf = bytearray()

    while i < n:
        c = s[i]
        if c == "{":
            flush_hex()
            stack.append((skip, uc, cp))
            i += 1
            continue
        if c == "}":
            flush_hex()
            if stack:
                skip, uc, cp = stack.pop()
            i += 1
            continue
        if c == "\\":
            i += 1
            if i >= n:
                break
            c = s[i]
            if c in "\\{}":
                flush_hex()
                if not skip:
                    out.append(c)
                i += 1
                continue
            if c == "'":
                try:
                    hexbuf.append(int(s[i + 1:i + 3], 16))
                except ValueError:
                    pass
                i += 3
                continue
            if c == "*":
                flush_hex()
                skip = True
                i += 1
                continue
            if c in _RTF_SPECIAL and not c.isalpha():
                flush_hex()
                if not skip:
                    out.append(_RTF_SPECIAL[c])
                i += 1
                continue
            if c in "\r\n":
                flush_hex()
                if not skip:
                    out.append("\n")
                i += 1
                continue
            m = re.compile(r"([a-zA-Z]+)(-?\d+)? ?").match(s, i)
            if not m:
                flush_hex()
                i += 1
                continue
            flush_hex()
            word, arg = m.group(1), m.group(2)
            i = m.end()
            if word in _RTF_DEST_SKIP:
                skip = True
            elif word == "ansicpg" and arg:
                cp = _RTF_CODEPAGES.get(int(arg), "cp1252")
            elif word == "mac":
                cp = "mac_roman"
            elif word == "pc":
                cp = "cp437"
            elif word == "pca":
                cp = "cp850"
            elif word == "uc" and arg:
                uc = max(0, int(arg))
            elif word == "u" and arg:
                code = int(arg)
                if code < 0:
                    code += 65536
                if not skip:
                    try:
                        out.append(chr(code))
                    except ValueError:
                        pass
                skip_chars = uc
            elif word == "bin" and arg:
                i += max(0, int(arg))
            elif word in _RTF_SPECIAL:
                if not skip:
                    out.append(_RTF_SPECIAL[word])
            continue
        # plain character
        if c in "\r\n":
            i += 1
            continue
        flush_hex()
        if not skip:
            if skip_chars:
                skip_chars -= 1
            else:
                out.append(c.encode("latin-1").decode(cp, errors="replace") if ord(c) > 127 else c)
        else:
            pass
        i += 1
    flush_hex()
    return "".join(out)


# ---------------------------------------------------------------- e-mail

def _message_text(msg, depth=0) -> str:
    head = []
    for h in ("From", "To", "Cc", "Date", "Subject"):
        v = msg.get(h)
        if v:
            head.append(f"{h}: {v}")
    plain, html, attachments = [], [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        disp = (part.get_content_disposition() or "")
        ctype = part.get_content_type()
        fname = part.get_filename()
        if disp == "attachment" or fname:
            attachments.append(fname or ctype)
            continue
        try:
            payload = part.get_content()
        except Exception:
            raw = part.get_payload(decode=True) or b""
            payload = decode_bytes(raw)
        if not isinstance(payload, str):
            continue
        if ctype == "text/plain":
            plain.append(payload)
        elif ctype == "text/html":
            html.append(html_to_text(payload))
        elif ctype == "message/rfc822":
            pass
    body = "\n".join(plain) if plain else "\n".join(html)
    text = "\n".join(head) + "\n\n" + body.strip()
    if attachments:
        text += "\n\n[Attachments: " + ", ".join(attachments) + "]"
    return text


def _email_text(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() == ".mbox":
        import mailbox
        box = mailbox.mbox(str(path))
        msgs = []
        for i, m in enumerate(box, 1):
            msg = email.message_from_bytes(m.as_bytes(), policy=policy.default)
            msgs.append(f"[Message {i}]\n" + _message_text(msg))
            if i >= 500:
                break
        return "\n\n".join(msgs)
    msg = email.message_from_bytes(data, policy=policy.default)
    return _message_text(msg)


# ---------------------------------------------------------------- subtitles

def _subtitle_text(path: Path) -> str:
    s = decode_bytes(path.read_bytes())
    ext = path.suffix.lower()
    if ext in (".ass", ".ssa"):
        lines = []
        in_events = False
        fmt = None
        for line in s.splitlines():
            st = line.strip()
            if st.startswith("["):
                in_events = st.lower() == "[events]"
                continue
            if not in_events:
                continue
            if st.lower().startswith("format:"):
                fmt = [f.strip().lower() for f in st[7:].split(",")]
                continue
            if st.lower().startswith("dialogue:"):
                body = st.split(":", 1)[1]
                idx = fmt.index("text") if fmt and "text" in fmt else 9
                txt = body.split(",", idx)[-1] if body.count(",") >= idx else body
                txt = re.sub(r"\{[^}]*\}", "", txt).replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
                lines.append(txt.strip())
        return "\n".join(lines)
    return s


# ---------------------------------------------------------------- public API

def _is_fb2_zip(path: Path) -> bool:
    return path.name.lower().endswith(".fb2.zip")


def format_of(path) -> str:
    """'document' for container/markup/email/subtitle formats, 'text' for plain text, '' if unknown."""
    path = Path(path)
    ext = path.suffix.lower()
    if _is_fb2_zip(path) or ext in DOCUMENT_EXTS:
        return "document"
    return ""


def is_container(path) -> bool:
    path = Path(path)
    return _is_fb2_zip(path) or path.suffix.lower() in CONTAINER_EXTS


def translated_path(src, code: str) -> Path:
    """Where a translated file is saved: containers become <stem>.<lang>.txt, text formats keep their extension."""
    src = Path(src)
    if _is_fb2_zip(src):
        return src.with_name(f"{src.name[:-len('.fb2.zip')]}.{code}.txt")
    if src.suffix.lower() in CONTAINER_EXTS:
        return src.with_name(f"{src.stem}.{code}.txt")
    return src.with_name(f"{src.stem}.{code}{src.suffix}")


def extract_text(path) -> str:
    """Return the text of a document or text file. Raises DocReadError for binary/unsupported files."""
    path = Path(path)
    if not path.is_file():
        raise DocReadError(f"File not found: {path}")
    try:
        size = path.stat().st_size
    except OSError as e:
        raise DocReadError(str(e))
    if size > MAX_FILE_BYTES:
        raise DocReadError("The file is too large to read.")
    ext = path.suffix.lower()
    try:
        if ext in PDF_EXTS:
            text = _pdf_text(path)
        elif ext in (".docx", ".docm", ".dotx"):
            text = _docx_text(path)
        elif ext in (".xlsx", ".xlsm", ".xltx"):
            text = _xlsx_text(path)
        elif ext in (".pptx", ".pptm", ".ppsx", ".potx"):
            text = _pptx_text(path)
        elif ext in (".odt", ".ods", ".odp", ".ott", ".ots", ".otp"):
            text = _odt_text(path)
        elif ext in (".fodt", ".fods", ".fodp"):
            text = _fodt_text(path)
        elif ext == ".epub":
            text = _epub_text(path)
        elif ext == ".fb2" or _is_fb2_zip(path):
            text = _fb2_text(path)
        elif ext in LEGACY_OFFICE_EXTS:
            text = _legacy_text(path)
        elif ext in RTF_EXTS:
            data = path.read_bytes()
            text = rtf_to_text(data) if data.lstrip()[:5] == b"{\\rtf" else _libreoffice_text(path)
        elif ext in MARKUP_EXTS:
            text = _markup_text(path)
        elif ext in EMAIL_EXTS:
            text = _email_text(path)
        elif ext in SUBTITLE_EXTS:
            text = _subtitle_text(path)
        else:
            data = path.read_bytes()
            if is_binary_data(data):
                # zip-based formats with a wrong extension
                if data[:4] == b"%PDF":
                    text = _pdf_text(path)
                else:
                    raise DocReadError("This file is binary and has no readable text.")
            else:
                text = decode_bytes(data)
    except DocReadError:
        raise
    except (zipfile.BadZipFile, ET.ParseError) as e:
        raise DocReadError(f"Could not read {path.name}: {e}")
    except Exception as e:  # keep attachment handling robust
        raise DocReadError(f"Could not read {path.name}: {e.__class__.__name__}: {e}")
    return _clean(text)


def read_snippet(path, limit_bytes: int):
    """(text, truncated) for chat context, cut at about limit_bytes of UTF-8."""
    text = extract_text(path)
    data = text.encode("utf-8")
    if len(data) <= limit_bytes:
        return text, False
    return data[:limit_bytes].decode("utf-8", errors="ignore"), True
