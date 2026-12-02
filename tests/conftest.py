from pathlib import Path

import pytest
from reportlab.lib import colors
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Table, TableStyle

from smartpdf.files import Context
from smartpdf.tools import CATALOG


def make_pdf(path: Path, pages: list[str], *, bookmarks: bool = False) -> Path:
    canvas = Canvas(str(path), pagesize=(360, 420), invariant=1)
    for index, text in enumerate(pages, 1):
        if bookmarks:
            name = f"chapter-{index}"
            canvas.bookmarkPage(name)
            canvas.addOutlineEntry(f"Chapter {index}", name)
        canvas.drawString(36, 360, text)
        canvas.showPage()
    canvas.save()
    return path


@pytest.fixture
def samples(tmp_path):
    return [
        make_pdf(
            tmp_path / "first.pdf",
            ["Alpha document. Astronomy studies the night sky.", "Bravo document. Planets orbit a central star."],
            bookmarks=True,
        ),
        make_pdf(tmp_path / "second.pdf", ["Charlie document. Rivers flow towards a sea."]),
    ]


@pytest.fixture
def table_pdf(tmp_path):
    path = tmp_path / "table.pdf"
    canvas = Canvas(str(path), pagesize=(360, 420), invariant=1)
    canvas.drawString(36, 370, "Inventory")
    table = Table([["Item", "Formula-like text"], ["Pencil", "=10+1"]], colWidths=[90, 120])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    table.wrapOn(canvas, 250, 200)
    table.drawOn(canvas, 36, 280)
    canvas.showPage()
    canvas.save()
    return path


@pytest.fixture
def run(tmp_path):
    def execute(key, inputs=(), options=None, *, filename=None, ctx=None):
        item = CATALOG[key]
        target = tmp_path / (filename or key + item.suffix)
        result = item.run(list(inputs), target, options or {}, ctx or Context())
        assert target.is_file() and target.stat().st_size > 0
        return target, result

    return execute
