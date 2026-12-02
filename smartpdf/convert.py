"""Image, document, spreadsheet and presentation conversions."""

from __future__ import annotations

import csv
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path
from shutil import copyfile
from zipfile import ZIP_DEFLATED, ZipFile

import pdfplumber
from docx import Document
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from PIL import Image, ImageOps, ImageSequence
from pptx import Presentation
from pptx.util import Inches
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from .files import Context, ToolError, atomic_output, executable, input_file, page_indexes, read_pdf, run_process
from .render import renderer

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
OFFICE_SUFFIXES = {".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".odt", ".odp", ".ods"}


def _white_background(image: Image.Image) -> Image.Image:
    clean = ImageOps.exif_transpose(image)
    rgba = clean.convert("RGBA")
    result = Image.new("RGB", rgba.size, "white")
    result.paste(rgba, mask=rgba.getchannel("A"))
    return result


def _paper(image: Image.Image, paper: str, orientation: str, margin: float) -> tuple[float, float]:
    if paper == "original":
        dpi = image.info.get("dpi", (96, 96))
        width = image.width * 72 / max(36, dpi[0] or 96) + 2 * margin
        height = image.height * 72 / max(36, dpi[1] or 96) + 2 * margin
    elif paper in {"a4", "letter"}:
        width, height = A4 if paper == "a4" else letter
    else:
        raise ToolError("Choose original, A4, or Letter paper.")
    if orientation == "landscape":
        width, height = max(width, height), min(width, height)
    elif orientation == "portrait":
        width, height = min(width, height), max(width, height)
    elif orientation != "auto":
        raise ToolError("Choose auto, portrait, or landscape orientation.")
    return width, height


def add_image_page(
    canvas: Canvas,
    image: Image.Image,
    size: tuple[float, float],
    margin: float = 0,
    *,
    original: Path | None = None,
) -> None:
    width, height = size
    free_width, free_height = width - 2 * margin, height - 2 * margin
    if min(free_width, free_height) <= 0:
        raise ToolError("The margin is too large for the selected paper.")
    scale = min(free_width / image.width, free_height / image.height)
    image_width, image_height = image.width * scale, image.height * scale
    canvas.setPageSize(size)
    canvas.drawImage(
        str(original) if original else ImageReader(image),
        (width - image_width) / 2,
        (height - image_height) / 2,
        image_width,
        image_height,
    )
    canvas.showPage()


def images_to_pdf(
    sources: list[Path],
    target: Path,
    ctx: Context,
    *,
    paper: str,
    orientation: str,
    margin: float,
    scan: bool = False,
    angle: float = 0,
) -> int:
    if not 0 <= margin <= 144 or not -45 <= angle <= 45:
        raise ToolError("Margins must be 0 to 144 points and deskew angles −45 to 45°.")
    count = 0
    with atomic_output(target, sources, ctx) as staged:
        canvas = Canvas(str(staged), pageCompression=1)
        for position, source in enumerate(sources, 1):
            ctx.update(position - 1, len(sources), f"Reading image {position} of {len(sources)}")
            source = input_file(source)
            if source.suffix.lower() not in IMAGE_SUFFIXES:
                raise ToolError(f"Unsupported image type: {source.name}")
            with Image.open(source) as document:
                for frame in ImageSequence.Iterator(document):
                    ctx.check()
                    orientation_tag = frame.getexif().get(274, 1)
                    if frame.width * frame.height > 40_000_000:
                        raise ToolError(f"Image exceeds 40 megapixels: {source.name}")
                    with _white_background(frame) as image:
                        if "dpi" in frame.info:
                            image.info["dpi"] = frame.info["dpi"]
                        original = (
                            source
                            if frame.format == "JPEG"
                            and frame.mode in {"RGB", "L"}
                            and orientation_tag == 1
                            and not scan
                            else None
                        )
                        size = _paper(image, paper, orientation, margin)
                        if scan:
                            with ImageOps.autocontrast(image.convert("L")) as contrast:
                                with contrast.rotate(
                                    angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255
                                ) as cleaned:
                                    add_image_page(canvas, cleaned, size, margin)
                        else:
                            add_image_page(canvas, image, size, margin, original=original)
                    count += 1
        canvas.save()
        if len(read_pdf(staged).pages) != count:
            raise ToolError("Image conversion produced a different number of pages.")
    return count


def images_from_pdf(
    source: Path, target: Path, ctx: Context, *, pages: str, dpi: int, quality: int, embedded: bool
) -> int:
    if not 1 <= quality <= 100:
        raise ToolError("JPEG quality must be between 1 and 100.")
    count = 0
    with atomic_output(target, [source], ctx) as staged, ZipFile(staged, "w", ZIP_DEFLATED) as archive:
        if embedded:
            reader = read_pdf(source)
            for index in page_indexes(pages, len(reader.pages)):
                ctx.check()
                for number, image in enumerate(reader.pages[index].images, 1):
                    suffix = Path(image.name).suffix.lower()
                    if suffix not in IMAGE_SUFFIXES | {".jp2"}:
                        suffix = ".bin"
                    archive.writestr(f"page-{index + 1:04}-image-{number:03}{suffix}", image.data)
                    count += 1
        else:
            with renderer(source) as document:
                indexes = page_indexes(pages, document.count)
                for done, index in enumerate(indexes):
                    ctx.update(done, len(indexes), f"Rendering page {done + 1} of {len(indexes)}")
                    with document.page(index, dpi=dpi) as image:
                        with archive.open(f"page-{index + 1:04}.jpg", "w") as entry:
                            image.save(entry, "JPEG", quality=quality, dpi=(dpi, dpi))
                        count += 1
        if not count:
            raise ToolError("The selected pages contain no embedded images.")
    return count


def _office_executable() -> str:
    path = executable(
        ("soffice.com", "soffice", "libreoffice"),
        [
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "LibreOffice/program/soffice.com",
        ],
    )
    if path is None:
        raise ToolError("Install LibreOffice to convert Office documents.")
    return path


def office_to_pdf(sources: list[Path], target: Path, ctx: Context, *, batch: bool = False) -> int:
    program = _office_executable()
    if any(source.suffix.lower() not in OFFICE_SUFFIXES for source in sources):
        raise ToolError("Choose a supported Word, Excel, PowerPoint or OpenDocument file.")
    with tempfile.TemporaryDirectory(prefix="smartpdf-office-") as temporary:
        root = Path(temporary)
        products = []
        for position, item in enumerate(sources, 1):
            ctx.update(position - 1, len(sources), f"Converting document {position} of {len(sources)}")
            source = input_file(item)
            work = root / f"job-{position}"
            work.mkdir()
            run_process(
                [
                    program,
                    f"-env:UserInstallation={(root / 'profile').as_uri()}",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(work),
                    str(source),
                ],
                ctx,
            )
            produced = work / (source.stem + ".pdf")
            read_pdf(produced)
            products.append(produced)
        with atomic_output(target, sources, ctx) as staged:
            if batch:
                with ZipFile(staged, "w", ZIP_DEFLATED) as archive:
                    for position, product in enumerate(products, 1):
                        ctx.check()
                        archive.write(product, f"document-{position:04}.pdf")
            else:
                copyfile(products[0], staged)
    return len(products)


def pdf_to_word(source: Path, target: Path, ctx: Context, *, pages: str) -> int:
    reader = read_pdf(source)
    indexes = page_indexes(pages, len(reader.pages))
    output = Document()
    with pdfplumber.open(source) as layout:
        for done, index in enumerate(indexes):
            ctx.update(done, len(indexes), f"Reconstructing page {done + 1} of {len(indexes)}")
            if done:
                output.add_page_break()
            page = layout.pages[index]
            tables = page.find_tables()
            body = page.filter(
                lambda obj, tables=tables: (
                    not any(
                        table.bbox[0] <= obj.get("x0", -1) <= table.bbox[2]
                        and table.bbox[1] <= obj.get("top", -1) <= table.bbox[3]
                        for table in tables
                    )
                )
            )
            for line in (body.extract_text() or "").splitlines():
                if line.strip():
                    output.add_paragraph(line)
            for table in tables:
                rows = table.extract()
                if not rows:
                    continue
                result = output.add_table(rows=0, cols=max(map(len, rows)))
                result.style = "Table Grid"
                for row in rows:
                    for cell, text in zip(result.add_row().cells, row, strict=False):
                        cell.text = text or ""
            for embedded in reader.pages[index].images:
                from io import BytesIO

                with BytesIO() as buffer:
                    try:
                        embedded.image.convert("RGB").save(buffer, "PNG")
                        buffer.seek(0)
                        output.add_picture(buffer, width=Inches(5))
                    except (AttributeError, OSError, ValueError):
                        continue
    with atomic_output(target, [source], ctx) as staged:
        output.save(staged)
    return len(indexes)


def pdf_to_slides(source: Path, target: Path, ctx: Context, *, pages: str, editable: bool) -> int:
    from io import BytesIO

    output = Presentation()
    output.slide_width, output.slide_height = Inches(13.333), Inches(7.5)
    reader = read_pdf(source)
    indexes = page_indexes(pages, len(reader.pages))
    with renderer(source) as document:
        for done, index in enumerate(indexes):
            ctx.update(done, len(indexes), f"Creating slide {done + 1} of {len(indexes)}")
            slide = output.slides.add_slide(output.slide_layouts[6])
            if editable:
                box = slide.shapes.add_textbox(Inches(0.5), Inches(0.5), Inches(12.3), Inches(6.5))
                box.text_frame.word_wrap = True
                box.text_frame.text = reader.pages[index].extract_text() or ""
            else:
                with document.page(index, dpi=144) as image, BytesIO() as buffer:
                    image.save(buffer, "PNG")
                    buffer.seek(0)
                    scale = min(output.slide_width / image.width, output.slide_height / image.height)
                    width, height = int(image.width * scale), int(image.height * scale)
                    slide.shapes.add_picture(
                        buffer,
                        (output.slide_width - width) // 2,
                        (output.slide_height - height) // 2,
                        width,
                        height,
                    )
    with atomic_output(target, [source], ctx) as staged:
        output.save(staged)
    return len(indexes)


def tables(source: Path, pages: str, ctx: Context) -> Iterator[tuple[int, list[list[str]]]]:
    reader = read_pdf(source)
    indexes = page_indexes(pages, len(reader.pages))
    with pdfplumber.open(source) as document:
        for done, index in enumerate(indexes):
            ctx.update(done, len(indexes), f"Finding tables on page {index + 1}")
            for table in document.pages[index].extract_tables():
                yield index + 1, [[value or "" for value in row] for row in table]


def _csv_cell(value: str) -> str:
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def pdf_to_spreadsheet(source: Path, target: Path, ctx: Context, *, pages: str, csv_output: bool) -> int:
    count = 0
    with atomic_output(target, [source], ctx) as staged:
        if csv_output:
            with staged.open("w", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream)
                for count, (page, rows) in enumerate(tables(source, pages, ctx), 1):
                    if count > 1:
                        writer.writerow([])
                    writer.writerow([f"Page {page}, table {count}"])
                    writer.writerows([_csv_cell(value) for value in row] for row in rows)
        else:
            workbook = Workbook(write_only=True)
            for count, (page, rows) in enumerate(tables(source, pages, ctx), 1):
                sheet = workbook.create_sheet(f"Page {page} Table {count}"[:31])
                for row in rows:
                    cells = [WriteOnlyCell(sheet, value=value) for value in row]
                    for cell in cells:
                        cell.data_type = "s"
                    sheet.append(cells)
            if count:
                workbook.save(staged)
            workbook.close()
        if not count:
            raise ToolError("No tables found. OCR scanned pages before extracting tables.")
    return count
