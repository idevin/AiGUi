import subprocess, zipfile, os
from pathlib import Path
from email.message import EmailMessage
D = Path("samples"); D.mkdir(exist_ok=True)
# PDFs via LibreOffice from HTML/DOCX
(D/"en.html").write_text("<html><head><title>Weather report</title><style>p{color:red}</style><script>alert(1)</script></head><body><h1>Morning news</h1><p>Good morning! The weather is beautiful today.</p><p>Please call me when you arrive at the station.</p></body></html>", encoding="utf-8")
from docx import Document
d = Document(); d.add_heading("Project plan", 1)
d.add_paragraph("The first paragraph describes the project goals.")
d.add_paragraph("Второй абзац написан по-русски.")
t = d.add_table(rows=2, cols=2); t.cell(0,0).text="Task"; t.cell(0,1).text="Owner"; t.cell(1,0).text="Design"; t.cell(1,1).text="Anna"
d.save(D/"plan.docx")
import openpyxl
wb = openpyxl.Workbook(); ws = wb.active; ws.title="Sales"
ws.append(["City","Amount"]); ws.append(["Berlin",120]); ws.append(["Москва",95.5])
wb.create_sheet("Notes").append(["Second sheet text"])
wb.save(D/"sales.xlsx")
from pptx import Presentation
p = Presentation(); s = p.slides.add_slide(p.slide_layouts[1]); s.shapes.title.text="Quarterly results"; s.placeholders[1].text="Revenue grew by ten percent"
p.save(D/"deck.pptx")
from odf.opendocument import OpenDocumentText, OpenDocumentSpreadsheet, OpenDocumentPresentation
from odf.text import P, H
from odf.table import Table, TableRow, TableCell
from odf.draw import Page, Frame, TextBox
od = OpenDocumentText(); od.text.addElement(H(outlinelevel=1, text="Open document title")); od.text.addElement(P(text="Текст в формате ODT.")); od.save(D/"note.odt")
ods = OpenDocumentSpreadsheet(); tb = Table(name="Data")
for r in (["Name","Score"],["Bob","7"]):
    tr = TableRow()
    for c in r:
        tc = TableCell(); tc.addElement(P(text=c)); tr.addElement(tc)
    tb.addElement(tr)
ods.spreadsheet.addElement(tb); ods.save(D/"data.ods")
odp = OpenDocumentPresentation(); pg = Page(masterpagename="Default"); fr = Frame(); bx = TextBox(); bx.addElement(P(text="Slide text in ODP")); fr.addElement(bx); pg.addElement(fr); odp.presentation.addElement(pg); odp.save(D/"slides.odp")
with zipfile.ZipFile(D/"book.epub","w") as z:
    z.writestr("mimetype","application/epub+zip")
    z.writestr("META-INF/container.xml",'<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
    z.writestr("OEBPS/content.opf",'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/><item id="c2" href="ch2.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>')
    z.writestr("OEBPS/ch1.xhtml","<html><body><h1>Chapter one</h1><p>It was a dark and stormy night.</p></body></html>")
    z.writestr("OEBPS/ch2.xhtml","<html><body><h1>Глава вторая</h1><p>Утро было тихим.</p></body></html>")
fb2 = '<?xml version="1.0" encoding="windows-1251"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info><book-title>Книга</book-title></title-info></description><body><section><p>Первый абзац книги.</p><empty-line/><p>Второй абзац.</p></section></body></FictionBook>'
(D/"book.fb2").write_bytes(fb2.encode("cp1251"))
with zipfile.ZipFile(D/"book.fb2.zip","w") as z: z.writestr("book.fb2", fb2.encode("cp1251"))
rtf = r"{\rtf1\ansi\ansicpg1251\deff0{\fonttbl{\f0 Times;}}{\*\generator test;}\f0\fs24 "
def enc(s): return "".join("\\'%02x" % b for b in s.encode("cp1251"))
rtf += enc("Привет, мир!") + r"\par " + "".join("\\u%d?" % ord(ch) for ch in "Юникод") + r" \u8212? dash\par Second line\par}"
(D/"cyr.rtf").write_text(rtf, encoding="latin-1")
m = EmailMessage(); m["From"]="alice@example.com"; m["To"]="bob@example.com"; m["Subject"]="Meeting tomorrow"
m.set_content("Hi Bob,\nCan we meet at noon?\nAlice"); m.add_attachment(b"x", maintype="application", subtype="octet-stream", filename="data.bin")
(D/"mail.eml").write_bytes(bytes(m))
(D/"subs.srt").write_text("1\n00:00:01,000 --> 00:00:03,000\nHello there.\n\n2\n00:00:04,000 --> 00:00:06,000\nHow are you?\n", encoding="utf-8")
(D/"subs.vtt").write_text("WEBVTT\n\n00:01.000 --> 00:03.000\nWelcome to the show.\n", encoding="utf-8")
(D/"subs.ass").write_text("[Script Info]\nTitle: x\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\nDialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\i1}Styled line{\\i0}\\NSecond line\n", encoding="utf-8")
(D/"table.csv").write_text("name,city\nOlga,Kazan\n", encoding="utf-8")
(D/"legacy1251.txt").write_bytes("Это текст в кодировке Windows-1251.\nВторая строка.".encode("cp1251"))
(D/"koi.txt").write_bytes("Текст в KOI8-R для проверки.".encode("koi8-r"))
(D/"utf16.txt").write_text("UTF-16 text here", encoding="utf-16")
(D/"config.yaml").write_text("key: value\n", encoding="utf-8")
(D/"data.xml").write_text('<?xml version="1.0"?><root><item id="1">Alpha</item><item id="2">Beta</item></root>', encoding="utf-8")
(D/"blob.bin").write_bytes(bytes(range(256))*20)
(D/"archive.zip").write_bytes(b"PK\x03\x04" + os.urandom(2000))
print("generated", sorted(p.name for p in D.iterdir()))
