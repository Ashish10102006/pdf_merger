import hashlib
import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader, PdfWriter

from smartpdf.files import ToolError, read_pdf
from smartpdf.render import renderer


@pytest.mark.parametrize("level", ["lossless", "low", "medium", "high"])
def test_compress_keeps_smaller_output(run, samples, level):
    result, sizes = run("compress", samples[:1], {"level": level})
    assert sizes["output_bytes"] == result.stat().st_size <= sizes["original_bytes"]
    assert "Alpha" in read_pdf(result).pages[0].extract_text()


def test_repair_incorrect_xref(run, samples, tmp_path):
    source = samples[0].read_bytes()
    broken = tmp_path / "broken.pdf"
    index = source.rindex(b"startxref") + len(b"startxref")
    end = source.index(b"%%EOF", index)
    broken.write_bytes(source[:index] + b"\n16\n" + source[end:])
    repaired, result = run("repair", [broken])
    assert result["recovered_pages"] == len(read_pdf(repaired).pages) == 2


def test_crop_rotated_has_expected_display_size(run, samples):
    rotated, _ = run("rotate", samples[:1], {"degrees": "90"})
    cropped, _ = run("crop", [rotated], {"area": "0.1,0.2,0.8,0.7", "pages": "1"})
    pages = read_pdf(cropped).pages
    assert float(pages[0].cropbox.width) == pytest.approx(294)
    assert float(pages[0].cropbox.height) == pytest.approx(180)
    with renderer(cropped) as document, document.page(0, dpi=72) as image:
        assert image.size == (294, 180)


def test_auto_crop_keeps_text(run, samples):
    cropped, _ = run("crop", samples[:1], {"area": "auto"})
    page = read_pdf(cropped).pages[0]
    assert float(page.cropbox.height) < 420
    assert "Alpha" in page.extract_text()


def test_image_pdf_zip_and_scan(run, tmp_path):
    png = tmp_path / "sample.png"
    tif = tmp_path / "sample.tif"
    with Image.new("RGBA", (160, 100), (10, 100, 210, 95)) as image:
        image.save(png)
        image.convert("RGB").save(tif, save_all=True, append_images=[image.convert("RGB")])
    document, count = run("image-pdf", [png, tif], {"paper": "a4", "orientation": "landscape"})
    assert count == 3
    assert float(read_pdf(document).pages[0].mediabox.width) > 800
    images, count = run("jpg", [document], {"pages": "2", "dpi": "72"})
    with ZipFile(images) as archive:
        assert count == 1 and archive.namelist() == ["page-0002.jpg"]
        with Image.open(BytesIO(archive.read("page-0002.jpg"))) as image:
            assert image.width > image.height
    embedded, count = run("embedded", [document], {"pages": "1"})
    assert count and ZipFile(embedded).testzip() is None
    scan, count = run("scan", [png], {"angle": "4"})
    assert count == len(read_pdf(scan).pages) == 1


def test_office_exports(run, table_pdf):
    word, _ = run("word", [table_pdf])
    doc = Document(word)
    assert any("Inventory" in paragraph.text for paragraph in doc.paragraphs)
    assert doc.tables[0].rows[1].cells[0].text == "Pencil"
    workbook, _ = run("excel", [table_pdf])
    data = load_workbook(workbook)
    try:
        assert data.active["B2"].value == "=10+1"
        assert data.active["B2"].data_type == "s"
    finally:
        data.close()
    csv, _ = run("csv", [table_pdf])
    assert "'=10+1" in csv.read_text(encoding="utf-8-sig")


@pytest.mark.parametrize("editable", ["true", "false"])
def test_slides(run, samples, editable):
    path, count = run("slides", samples[:1], {"editable": editable})
    slides = Presentation(path).slides
    assert count == len(slides) == 2
    if editable == "true":
        assert "Alpha" in slides[0].shapes[0].text
    else:
        assert slides[0].shapes[0].image.size[0] > 300


def test_extract_text_data_markdown_and_attachments(run, table_pdf, tmp_path):
    text, _ = run("text", [table_pdf])
    assert "Inventory" in text.read_text(encoding="utf-8")
    metadata, _ = run("extract-json", [table_pdf])
    assert json.loads(metadata.read_text(encoding="utf-8"))["pages"][0]["tables"][0][0][0] == "Item"
    markdown, _ = run("markdown", [table_pdf])
    assert "| Pencil |" in markdown.read_text(encoding="utf-8")
    with_attachment = tmp_path / "attachment.pdf"
    writer = PdfWriter(clone_from=table_pdf)
    writer.add_attachment("../filename.txt", b"payload")
    writer.write(with_attachment)
    exported, _ = run("extract-bundle", [with_attachment])
    with ZipFile(exported) as archive:
        assert archive.read("attachments/item-0001.bin") == b"payload"
        assert "../filename.txt" not in archive.namelist()


def test_number_watermark_edit_and_compare(run, samples):
    source = samples[0]
    divided, _ = run("numbers", [source], {"start": "7", "pattern": "Sheet {n} of {total}"})
    assert "Sheet 7 of 2" in read_pdf(divided).pages[0].extract_text()
    marked, _ = run("watermark", [source], {"text": "Internal review"})
    assert "Internal review" in read_pdf(marked).pages[0].extract_text()
    revised, _ = run("edit", [source], {"text": "SAMPLE-REVIEW", "pages": "2"})
    assert "SAMPLE-REVIEW" in read_pdf(revised).pages[1].extract_text()
    report, result = run("compare", [source, revised])
    content = report.read_text(encoding="utf-8")
    assert result["changed_pages"] == 1
    assert "SAMPLE-REVIEW" in content and "data:image/jpeg;base64," in content


def test_aes_encryption_and_sha256(run, samples):
    password = "First-sample!123"
    encrypted, _ = run("protect", samples[:1], {"password": password, "printing": "false", "copying": "false"})
    reader = PdfReader(encrypted)
    assert reader.is_encrypted and reader.trailer["/Encrypt"].get("/Length") == 256
    with pytest.raises(ToolError, match="incorrect"):
        run("unlock", [encrypted], {"password": "wrong"})
    unlocked, _ = run("unlock", [encrypted], {"password": password})
    assert not read_pdf(unlocked).is_encrypted
    assert "Alpha" in read_pdf(unlocked).pages[0].extract_text()
    digest = hashlib.sha256(unlocked.read_bytes()).hexdigest()
    evidence, _ = run("integrity", [unlocked], {"expected": digest})
    assert json.loads(evidence.read_text(encoding="utf-8"))["files"][0]["matches"] is True
