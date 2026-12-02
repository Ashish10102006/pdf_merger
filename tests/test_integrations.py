import os
import sys
from pathlib import Path

import pytest
from docx import Document
from PIL import Image, ImageDraw, ImageFont

from smartpdf.convert import _office_executable
from smartpdf.external import _ghostscript, _verapdf
from smartpdf.files import ToolError, executable, read_pdf

pytestmark = pytest.mark.integration


def test_local_html_is_offline_and_prints_css(run, tmp_path):
    if not sys.platform.startswith("win"):
        pytest.skip("This smoke test expects Microsoft Edge on Windows.")
    path = (
        Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
        / "Microsoft/Edge/Application/msedge.exe"
    )
    if not path.exists():
        pytest.skip("Microsoft Edge is unavailable.")
    source = tmp_path / "sample.html"
    source.write_text(
        "<style>h1 {color: green}</style><h1>Local print</h1>"
        '<script>document.write("Script should not run")</script>'
        '<img src="file:///C:/Windows/win.ini">',
        encoding="utf-8",
    )
    destination, count = run("html-pdf", [source], {"paper": "Letter"})
    assert count == 1
    text = read_pdf(destination).pages[0].extract_text()
    assert "Local print" in text and "Script should not run" not in text


def test_libreoffice_docx_and_batch(run, tmp_path):
    try:
        _office_executable()
    except ToolError:
        pytest.skip("LibreOffice is unavailable.")
    source = tmp_path / "office.docx"
    document = Document()
    document.add_paragraph("SmartPDF Office fixture")
    document.save(source)
    pdf, _ = run("office-pdf", [source])
    assert "SmartPDF Office fixture" in read_pdf(pdf).pages[0].extract_text()
    _, count = run("office-batch", [source, source])
    assert count == 2


def test_tesseract_text_layer(run, tmp_path):
    fallback = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR/tesseract.exe"
    if executable(("tesseract",), [fallback]) is None:
        pytest.skip("Tesseract is unavailable.")
    source = tmp_path / "scan.png"
    with Image.new("L", (900, 280), "white") as image:
        ImageDraw.Draw(image).text((40, 80), "Smart PDF sample", font=ImageFont.load_default(60), fill="black")
        image.save(source)
    scan, _ = run("image-pdf", [source], {"margin": "0"})
    ocr, count = run("ocr", [scan])
    assert count == 1 and "Smart PDF" in read_pdf(ocr).pages[0].extract_text()


def test_pdfa_validation(run, samples):
    if _ghostscript() is None or _verapdf() is None:
        pytest.skip("Ghostscript or the veraPDF CLI is unavailable.")
    target, count = run("pdfa", samples[:1], {"level": "2"})
    assert count == len(read_pdf(target).pages) == 2
