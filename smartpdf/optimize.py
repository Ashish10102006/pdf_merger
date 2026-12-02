"""Compress and repair via qpdf, and crop via PDF page boxes."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from shutil import copyfile

import pikepdf
from PIL import Image, ImageChops
from pypdf import PdfWriter
from pypdf.generic import RectangleObject

from .files import Context, ToolError, atomic_output, page_indexes, pdf_input, read_pdf, rectangle, save_pdf
from .render import renderer


def _compress_images(pdf: pikepdf.Pdf, edge: int, quality: int, ctx: Context) -> None:
    for obj in pdf.objects:
        ctx.check()
        if not isinstance(obj, pikepdf.Stream) or obj.get("/Subtype") != pikepdf.Name.Image:
            continue
        if any(key in obj for key in ("/SMask", "/Mask", "/Decode", "/ImageMask")):
            continue
        if obj.get("/ColorSpace") not in (pikepdf.Name.DeviceRGB, pikepdf.Name.DeviceGray):
            continue
        if int(obj.get("/Width", 0)) * int(obj.get("/Height", 0)) > 36_000_000:
            continue
        try:
            with pikepdf.PdfImage(obj).as_pil_image() as image, BytesIO() as output:
                if image.mode not in {"L", "RGB"}:
                    continue
                image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
                image.save(output, format="JPEG", quality=quality, optimize=True)
                if output.tell() >= len(obj.read_raw_bytes()):
                    continue
                obj.write(output.getvalue(), filter=pikepdf.Name.DCTDecode)
                obj["/Width"], obj["/Height"] = image.size
                obj["/BitsPerComponent"] = 8
        except (pikepdf.PdfError, NotImplementedError, ValueError, OSError):
            # Leave image encodings we cannot safely rewrite untouched.
            continue


def compress(source: Path, target: Path, ctx: Context, *, level: str) -> dict[str, int | float]:
    source = pdf_input(source)
    settings = {"lossless": None, "low": (2500, 86), "medium": (1700, 72), "high": (1100, 55)}
    if level not in settings:
        raise ToolError("Choose lossless, low, medium, or high compression.")
    size_before = source.stat().st_size
    ctx.update(0, 2, "Optimizing the PDF")
    with atomic_output(target, [source], ctx) as staged:
        with pikepdf.open(source) as pdf:
            count = len(pdf.pages)
            if parameters := settings[level]:
                _compress_images(pdf, *parameters, ctx)
            pdf.save(
                staged,
                compress_streams=True,
                recompress_flate=True,
                object_stream_mode=pikepdf.ObjectStreamMode.generate,
            )
        ctx.update(1, 2, "Verifying the compressed PDF")
        if len(read_pdf(staged).pages) != count:
            raise ToolError("The compressed PDF has a different page count.")
        if staged.stat().st_size >= size_before:
            copyfile(source, staged)
        size_after = staged.stat().st_size
    return {
        "original_bytes": size_before,
        "output_bytes": size_after,
        "reduction_percent": round(100 * (1 - size_after / size_before), 2),
    }


def repair(source: Path, target: Path, ctx: Context) -> dict[str, int]:
    source = pdf_input(source, require_header=False)
    with atomic_output(target, [source], ctx) as staged:
        try:
            with pikepdf.open(source, attempt_recovery=True) as pdf:
                pages = len(pdf.pages)
                warnings = len(pdf.check_pdf_syntax())
                pdf.save(staged)
        except pikepdf.PdfError as exc:
            raise ToolError("qpdf could not recover a readable document.") from exc
        if len(read_pdf(staged).pages) != pages:
            raise ToolError("The repaired PDF did not pass page-count verification.")
    return {"recovered_pages": pages, "syntax_warnings": warnings}


def _content_rectangle(image: Image.Image) -> tuple[float, float, float, float] | None:
    gray = image.convert("L")
    difference = ImageChops.invert(gray).point(lambda value: 255 if value > 30 else 0)
    box = difference.getbbox()
    if not box:
        return None
    width, height = image.size
    left, top, right, bottom = box
    padding = 0.02
    return (
        max(0, left / width - padding),
        max(0, top / height - padding),
        min(1, right / width + padding),
        min(1, bottom / height + padding),
    )


def crop(source: Path, target: Path, ctx: Context, *, pages: str, area: str) -> int:
    writer = PdfWriter(clone_from=read_pdf(source))
    indexes = page_indexes(pages, len(writer.pages))
    if area.strip().lower() == "auto":
        with renderer(source) as document:
            selections = {}
            for index in indexes:
                ctx.check()
                with document.page(index, max_edge=800) as image:
                    selections[index] = _content_rectangle(image)
    else:
        selected = rectangle(area)
        selections = dict.fromkeys(indexes, selected)
    count = 0
    for index, bounds in selections.items():
        ctx.check()
        if not bounds:
            continue
        page = writer.pages[index]
        page.transfer_rotation_to_content()
        box = page.cropbox
        x, y = map(float, box.lower_left)
        width, height = float(box.width), float(box.height)
        left, top, right, bottom = bounds
        page.cropbox = RectangleObject(
            (x + left * width, y + (1 - bottom) * height, x + right * width, y + (1 - top) * height)
        )
        count += 1
    save_pdf(writer, target, [source], ctx, len(writer.pages))
    return count
