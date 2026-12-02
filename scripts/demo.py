"""Create synthetic documents for a SmartPDF walkthrough."""

from __future__ import annotations

import argparse
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas


def create_document(target: Path, title: str, pages: list[tuple[tuple[int, int], str]]) -> None:
    if target.exists():
        raise FileExistsError(f"Demo file already exists: {target}")
    canvas = Canvas(str(target), pageCompression=1, invariant=1)
    canvas.setTitle(title)
    for index, (size, label) in enumerate(pages, 1):
        width, height = size
        canvas.setPageSize(size)
        canvas.setFillColor(HexColor("#e4eee7"))
        canvas.rect(0, height - 170, width, 170, stroke=0, fill=1)
        canvas.setFillColor(HexColor("#164d3e"))
        canvas.setFont("Helvetica-Bold", 24)
        canvas.drawString(46, height - 80, title)
        canvas.setFont("Helvetica", 14)
        canvas.drawString(46, height - 116, label)
        canvas.setFont("Helvetica", 12)
        canvas.drawString(46, height - 218, "Synthetic document for the SmartPDF Toolkit walkthrough.")
        canvas.drawString(46, height - 245, "Sample email for redaction: demo@example.invalid")
        canvas.drawString(46, 42, f"Page {index}")
        canvas.showPage()
    canvas.save()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/demo"))
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)
    create_document(output / "intro.pdf", "Document overview", [((540, 680), "Introduction")])
    create_document(
        output / "appendix.pdf",
        "Reference material",
        [((700, 480), "Landscape appendix"), ((540, 680), "Portrait appendix")],
    )
    print(output.resolve())


if __name__ == "__main__":
    main()
