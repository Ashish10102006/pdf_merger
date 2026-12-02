"""Vector overlays, page numbering, AcroForms and comparison reports."""

from __future__ import annotations

import base64
import difflib
import html
import json
import math
from io import BytesIO
from pathlib import Path

from PIL import ImageChops
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import NameObject
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, letter
from reportlab.pdfgen.canvas import Canvas

from .files import Context, ToolError, atomic_output, input_file, page_indexes, read_pdf, rectangle, save_pdf
from .render import renderer


def _compose(writer: PdfWriter, index: int, paint, *, over: bool = True) -> None:
    page = writer.pages[index]
    page.transfer_rotation_to_content()
    box = page.cropbox
    width, height = float(box.width), float(box.height)
    if min(width, height) <= 0:
        raise ToolError("The selected page has invalid dimensions.")
    with BytesIO() as data:
        canvas = Canvas(data, pagesize=(width, height), pageCompression=1)
        paint(canvas, width, height)
        canvas.showPage()
        canvas.save()
        data.seek(0)
        overlay = PdfReader(data).pages[0]
        page.merge_transformed_page(
            overlay, Transformation().translate(float(box.left), float(box.bottom)), over=over
        )


def _color(value: str):
    try:
        return HexColor(value)
    except (TypeError, ValueError) as exc:
        raise ToolError("Use a color in #RRGGBB format.") from exc


def _bounds(rect, width, height):
    left, top, right, bottom = rect
    return left * width, (1 - bottom) * height, (right - left) * width, (bottom - top) * height


def overlay(
    source: Path,
    target: Path,
    ctx: Context,
    *,
    pages: str,
    area: str,
    kind: str,
    text: str,
    image: Path | None,
    size: int,
    color: str,
    opacity: float,
    angle: float,
    behind: bool = False,
) -> int:
    if not 6 <= size <= 200 or not 0 < opacity <= 1 or not -360 <= angle <= 360:
        raise ToolError("Choose a font size of 6 to 200, opacity above 0 to 1, and rotation −360 to 360°.")
    if kind == "image" and image is None or kind == "text" and not text.strip():
        raise ToolError("Enter text or choose an image for the selected overlay.")
    if kind not in {"text", "image", "rect", "line", "arrow", "highlight", "underline", "freehand"}:
        raise ToolError("Choose an overlay type.")
    extra = input_file(image) if kind == "image" and image is not None else None
    bounds = rectangle(area)
    ink = _color(color)
    stroke = []
    if kind == "freehand":
        try:
            stroke = [tuple(map(float, item.split(","))) for item in text.split(";")]
        except ValueError as exc:
            raise ToolError("Enter stroke points like 0.2,0.3;0.3,0.4;0.4,0.3.") from exc
        if len(stroke) < 2 or any(len(point) != 2 or not all(0 <= v <= 1 for v in point) for point in stroke):
            raise ToolError("Enter two or more normalized stroke points.")

    def paint(canvas: Canvas, width: float, height: float):
        x, y, w, h = _bounds(bounds, width, height)
        canvas.setFillColor(ink)
        canvas.setStrokeColor(ink)
        canvas.setFillAlpha(opacity)
        canvas.setStrokeAlpha(opacity)
        canvas.setLineWidth(max(1, size / 12))
        if kind == "text":
            canvas.translate(x + w / 2, y + h / 2)
            canvas.rotate(angle)
            canvas.setFont("Helvetica", size)
            for row, line in enumerate(text.splitlines()):
                canvas.drawCentredString(0, -size * (row * 1.2 + 0.3), line)
        elif kind == "image":
            canvas.translate(x + w / 2, y + h / 2)
            canvas.rotate(angle)
            canvas.drawImage(str(extra), -w / 2, -h / 2, w, h, preserveAspectRatio=True, mask="auto")
        elif kind in {"rect", "highlight"}:
            canvas.rect(x, y, w, h, stroke=int(kind == "rect"), fill=int(kind == "highlight"))
        elif kind == "freehand":
            path = canvas.beginPath()
            path.moveTo(stroke[0][0] * width, (1 - stroke[0][1]) * height)
            for px, py in stroke[1:]:
                path.lineTo(px * width, (1 - py) * height)
            canvas.drawPath(path)
        else:
            height_delta = 0 if kind == "underline" else h
            canvas.line(x, y, x + w, y + height_delta)
            if kind == "arrow":
                bearing = math.atan2(h, w)
                for offset in (-0.55, 0.55):
                    canvas.line(
                        x + w,
                        y + h,
                        x + w - 12 * math.cos(bearing + offset),
                        y + h - 12 * math.sin(bearing + offset),
                    )

    writer = PdfWriter(clone_from=read_pdf(source))
    indexes = page_indexes(pages, len(writer.pages))
    for done, index in enumerate(indexes):
        ctx.update(done, len(indexes), f"Editing page {index + 1}")
        _compose(writer, index, paint, over=not behind)
    save_pdf(writer, target, [source, *([extra] if extra else [])], ctx, len(writer.pages))
    return len(indexes)


def page_numbers(
    source: Path,
    target: Path,
    ctx: Context,
    *,
    pages: str,
    start: int,
    pattern: str,
    position: str,
    size: int,
    font: str,
) -> int:
    if start < 0 or not 6 <= size <= 36 or position not in {"left", "center", "right"}:
        raise ToolError("Choose a nonnegative starting number, font size 6 to 36, and a valid position.")
    if font not in {"Helvetica", "Times-Roman", "Courier"}:
        raise ToolError("Choose Helvetica, Times-Roman, or Courier.")
    from string import Formatter

    try:
        if any(
            field not in {None, "n", "total"} or spec or conversion
            for _, field, spec, conversion in Formatter().parse(pattern)
        ):
            raise ValueError
    except ValueError as exc:
        raise ToolError("Use only {n} and {total} as numbering placeholders.") from exc
    writer = PdfWriter(clone_from=read_pdf(source))
    indexes = page_indexes(pages, len(writer.pages))

    def paint(canvas: Canvas, width: float, height: float):
        canvas.setFont(font, size)
        if position == "center":
            canvas.drawCentredString(width / 2, min(24, height / 8), label)
        elif position == "right":
            canvas.drawRightString(width - min(24, width / 8), min(24, height / 8), label)
        else:
            canvas.drawString(min(24, width / 8), min(24, height / 8), label)

    for done, index in enumerate(indexes):
        ctx.update(done, len(indexes), f"Numbering page {index + 1}")
        label = pattern.format(n=start + done, total=len(indexes))
        _compose(writer, index, paint)
    save_pdf(writer, target, [source], ctx, len(writer.pages))
    return len(indexes)


def _json_object(text: str):
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ToolError(f"Invalid JSON near line {exc.lineno}, column {exc.colno}.") from exc
    if not isinstance(decoded, dict):
        raise ToolError("Enter a JSON object enclosed in braces.")
    return decoded


def create_form(target: Path, ctx: Context, *, specification: str) -> int:
    specs = _json_object(specification)
    fields = specs.get("fields")
    if not isinstance(fields, list) or not 1 <= len(fields) <= 12:
        raise ToolError("Provide a fields array with one to twelve field definitions.")
    names = set()
    with atomic_output(target, [], ctx) as staged:
        canvas = Canvas(str(staged), pagesize=A4 if specs.get("paper") == "A4" else letter)
        canvas.setFont("Helvetica-Bold", 18)
        canvas.drawString(54, 730, str(specs.get("title", "SmartPDF Form"))[:70])
        form = canvas.acroForm
        for index, field in enumerate(fields):
            ctx.check()
            if not isinstance(field, dict) or not isinstance(field.get("name"), str):
                raise ToolError("Each field needs a name and type.")
            name, kind = field["name"], field.get("type", "text")
            if not name or "." in name or len(name) > 60 or name in names:
                raise ToolError("Field names must be unique, up to 60 characters, and contain no periods.")
            names.add(name)
            y = 680 - index * 52
            canvas.setFont("Helvetica", 11)
            canvas.drawString(54, y + 24, str(field.get("label", name))[:72])
            if kind == "text":
                form.textfield(
                    name=name, value=str(field.get("value", "")), x=54, y=y, width=370, height=20, fontSize=10
                )
            elif kind == "checkbox":
                form.checkbox(
                    name=name, checked=bool(field.get("value", False)), x=54, y=y, size=16, fieldFlags=""
                )
            elif kind in {"dropdown", "radio"}:
                options = field.get("options")
                if (
                    not isinstance(options, list)
                    or not 2 <= len(options) <= 5
                    or any(not isinstance(item, str) or not item or len(item) > 22 for item in options)
                    or len(set(options)) != len(options)
                ):
                    raise ToolError("Choice fields need two to five distinct short string options.")
                value = field.get("value", options[0])
                if value not in options:
                    raise ToolError("The default value must be one of the field's options.")
                if kind == "dropdown":
                    form.choice(
                        name=name, value=value, options=options, x=54, y=y, width=370, height=20, fontSize=10
                    )
                else:
                    for button, option in enumerate(options):
                        x = 54 + button * 99
                        form.radio(
                            name=name,
                            value=option,
                            selected=option == value,
                            x=x,
                            y=y,
                            size=14,
                            fieldFlags="radio noToggleToOff",
                        )
                        canvas.setFont("Helvetica", 8)
                        canvas.drawString(x + 17, y + 4, option[:18])
            else:
                raise ToolError("Supported field types are text, checkbox, dropdown and radio.")
        canvas.showPage()
        canvas.save()
        if set((read_pdf(staged).get_fields() or {})) != names:
            raise ToolError("The generated form fields did not pass validation.")
    return len(names)


def form_values(source: Path, target: Path, ctx: Context) -> int:
    fields = read_pdf(source).get_fields() or {}
    with atomic_output(target, [source], ctx) as staged:
        data = {name: str(field.get("/V", "")) for name, field in fields.items()}
        staged.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(fields)


def fill_form(source: Path, target: Path, ctx: Context, *, values: str, flatten: bool) -> int:
    incoming = _json_object(values)
    writer = PdfWriter(clone_from=read_pdf(source))
    fields = writer.get_fields() or {}
    if not fields:
        raise ToolError("This PDF does not contain an interactive AcroForm.")
    if missing := incoming.keys() - fields.keys():
        raise ToolError(f"Unknown form field: {sorted(missing)[0]}")
    updates = {}
    for name, field in fields.items():
        if field.get("/FT") == "/Sig":
            if flatten or name in incoming:
                raise ToolError("Use a signature-specific tool for PDF signature fields.")
        elif flatten or name in incoming:
            value = incoming.get(name, field.get("/V", "/Off" if field.get("/FT") == "/Btn" else ""))
            if field.get("/FT") == "/Btn":
                if isinstance(value, bool):
                    allowed = [str(option) for option in field.get("/_States_", []) if str(option) != "/Off"]
                    value = allowed[0] if value and allowed else "/Off"
                value = str(value)
                if not value.startswith("/"):
                    value = "/" + value
                if value not in {str(option) for option in field.get("/_States_", [])} | {"/Off"}:
                    raise ToolError(f"Invalid button state for {name}.")
            elif not isinstance(value, (str, int, float)):
                raise ToolError(f"Use a plain text or numeric value for {name}.")
            updates[name] = str(value)
    if not updates:
        raise ToolError("Enter at least one field to update.")
    writer.update_page_form_field_values(None, updates, auto_regenerate=False, flatten=flatten)
    if flatten:
        writer.remove_annotations(subtypes="/Widget")
        writer.root_object.pop(NameObject("/AcroForm"), None)
    with atomic_output(target, [source], ctx) as staged:
        writer.write(staged)
        verified = read_pdf(staged)
        if flatten:
            any_widgets = any(
                ref.get_object().get("/Subtype") == "/Widget"
                for page in verified.pages
                for ref in page.get("/Annots", [])
            )
            if verified.get_fields() or any_widgets:
                raise ToolError("The form still contains interactive widgets.")
        else:
            result = verified.get_fields() or {}
            for name, value in updates.items():
                if name not in result or str(result[name].get("/V", "")) != value:
                    raise ToolError(f"Field {name} could not be verified.")
    return len(updates)


def _thumbnail(image) -> str:
    with BytesIO() as buffer:
        image.save(buffer, "JPEG", quality=70)
        return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def compare(sources: list[Path], target: Path, ctx: Context, *, visual: bool) -> dict[str, int]:
    first, second = map(read_pdf, sources)
    limit = max(len(first.pages), len(second.pages))
    if limit > 250:
        raise ToolError("Comparison reports are limited to 250 pages per document.")
    count = 0
    with (
        atomic_output(target, sources, ctx) as staged,
        staged.open("w", encoding="utf-8") as report,
        renderer(sources[0]) as left,
        renderer(sources[1]) as right,
    ):
        report.write(
            "<!doctype html><meta charset=utf-8><title>PDF comparison</title>"
            "<style>body{font:15px system-ui;margin:3rem auto;max-width:1120px;padding:0 1rem}"
            "section{border-top:1px solid #ddd;padding:1rem 0}img{width:48%;vertical-align:top}"
            "pre{white-space:pre-wrap;background:#eff3f1;padding:1rem}strong{color:#174c42}</style>"
            f"<h1>PDF comparison</h1><p>{html.escape(sources[0].name)} ({left.count} pages) &rarr; "
            f"{html.escape(sources[1].name)} ({right.count} pages)</p>"
        )
        for index in range(limit):
            ctx.update(index, limit, f"Comparing page {index + 1}")
            if index >= min(left.count, right.count):
                count += 1
                report.write(
                    f"<section><h2>Page {index + 1}</h2><p>Page "
                    f"{'added' if index >= left.count else 'removed'}.</p></section>"
                )
                continue
            a = first.pages[index].extract_text() or ""
            b = second.pages[index].extract_text() or ""
            preview = ""
            if visual:
                with left.page(index, max_edge=400) as old, right.page(index, max_edge=400) as new:
                    if old.size != new.size or ImageChops.difference(old, new).getbbox():
                        preview = (
                            f'<img alt="Original page" src="{_thumbnail(old)}"> '
                            f'<img alt="Revised page" src="{_thumbnail(new)}">'
                        )
            if a == b and not preview:
                continue
            count += 1
            delta = "\n".join(
                difflib.unified_diff(
                    a[:24000].splitlines(), b[:24000].splitlines(), fromfile="Original", tofile="Revised"
                )
            )
            report.write(f"<section><h2>Page {index + 1}</h2>{preview}")
            if delta:
                report.write(f"<pre>{html.escape(delta)}</pre>")
            report.write("</section>")
        report.write(f"<p><strong>{count} changed page positions</strong></p>")
    return {"changed_pages": count, "original_pages": left.count, "revised_pages": right.count}
