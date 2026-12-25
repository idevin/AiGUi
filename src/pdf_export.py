"""Write translated text to a clean Unicode PDF (A4) with WeasyPrint, locally.

Runs safely from a worker thread: WeasyPrint does not use Qt. If WeasyPrint is not
available, falls back to the `weasyprint` command, then to headless LibreOffice.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

CSS = """
@page { size: A4; margin: 20mm 18mm 22mm 18mm;
        @bottom-center { content: counter(page); font-family: "Noto Sans", "DejaVu Sans", sans-serif;
                         font-size: 9pt; color: #666; } }
html { font-family: "Noto Sans", "Noto Sans CJK JP", "DejaVu Sans", sans-serif; font-size: 11pt; line-height: 1.5; }
body { margin: 0; }
h1.title { font-size: 20pt; text-align: center; margin: 30mm 0 4mm 0; line-height: 1.25; }
p.subtitle { text-align: center; color: #555; margin: 0 0 20mm 0; }
h2 { font-size: 15pt; margin: 1.4em 0 0.6em 0; line-height: 1.3; page-break-after: avoid; }
p { margin: 0 0 0.55em 0; text-align: justify; hyphens: auto; orphans: 2; widows: 2; }
p.dialogue { text-align: left; }
"""


class PdfExportError(Exception):
    pass


def _looks_like_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 60 or len(s.split()) > 8:
        return False
    if s[-1] in ".!?,;:…" or s[0] in "-—–\"«“":
        return False
    return True


def text_to_html(text: str, title: str = "", subtitle: str = "") -> str:
    lines = (text or "").replace("\r\n", "\n").split("\n")
    body = []
    if title:
        body.append(f'<h1 class="title" lang="en">{html.escape(title)}</h1>')
        if subtitle:
            body.append(f'<p class="subtitle">{html.escape(subtitle)}</p>')
    first = True
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        if first and title and s == title.strip():
            first = False
            continue
        first = False
        if re.match(r"^\[(?:Page|Slide|Sheet)[^\]]*\]$", s) or _looks_like_heading(s):
            body.append(f"<h2>{html.escape(s)}</h2>")
        else:
            cls = ' class="dialogue"' if s[0] in "-—–" else ""
            body.append(f"<p{cls}>{html.escape(s)}</p>")
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><style>' + CSS + "</style></head><body>"
            + "\n".join(body) + "</body></html>")


def write_pdf(text: str, dest, title: str = "", subtitle: str = "") -> Path:
    dest = Path(dest)
    doc = text_to_html(text, title, subtitle)
    tmp = dest.with_name(dest.name + ".part")
    try:
        try:
            import weasyprint  # type: ignore
            weasyprint.HTML(string=doc, base_url=str(dest.parent)).write_pdf(str(tmp))
        except ImportError:
            with tempfile.TemporaryDirectory(prefix="aigui-pdf-") as td:
                src = Path(td) / "doc.html"
                src.write_text(doc, encoding="utf-8")
                if shutil.which("weasyprint"):
                    subprocess.run(["weasyprint", str(src), str(tmp)], check=True, timeout=600,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                elif shutil.which("libreoffice") or shutil.which("soffice"):
                    soffice = shutil.which("libreoffice") or shutil.which("soffice")
                    subprocess.run([soffice, f"-env:UserInstallation={(Path(td) / 'prof').as_uri()}", "--headless",
                                    "--convert-to", "pdf:writer_web_pdf_Export", "--outdir", td, str(src)],
                                   check=True, timeout=600, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                    shutil.move(str(Path(td) / "doc.pdf"), str(tmp))
                else:
                    raise PdfExportError("PDF export needs WeasyPrint or LibreOffice.")
        os.replace(tmp, dest)
    except PdfExportError:
        raise
    except Exception as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise PdfExportError(f"could not write PDF: {e}")
    return dest
