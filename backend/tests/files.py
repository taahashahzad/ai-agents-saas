"""Small in-memory document fixtures for the upload regression tests."""
from io import BytesIO

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def make_pdf(text="Hello"):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    content = DecodedStreamObject()
    escaped = text.replace(chr(92), chr(92) * 2).replace("(", chr(92) + "(").replace(")", chr(92) + ")")
    content.set_data(f"BT /F1 12 Tf 30 720 Td ({escaped}) Tj ET".encode("ascii"))
    page.replace_contents(content)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def make_blank_pdf():
    return make_pdf("")


def make_docx(paragraphs, rows):
    document = Document()
    for value in paragraphs:
        document.add_paragraph(value)
    if rows:
        table = document.add_table(rows=0, cols=len(rows[0]))
        for values in rows:
            for cell, value in zip(table.add_row().cells, values):
                cell.text = value
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def make_broken_docx():
    from zipfile import ZipFile

    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("[Content_Types].xml", "<broken>")
        archive.writestr("word/document.xml", "<broken>")
    return output.getvalue()
