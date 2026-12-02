"""Export document data without opening links or launching attachments."""

from __future__ import annotations

import json
import re
from pathlib import Path
from statistics import median
from zipfile import ZIP_DEFLATED, ZipFile

import pdfplumber

from .files import Context, ToolError, atomic_output, page_indexes, read_pdf


def _page_record(page, number: int) -> dict:
    links = []
    for reference in page.get("/Annots", []):
        annotation = reference.get_object()
        if annotation.get("/Subtype") == "/Link":
            action = annotation.get("/A", {})
            if action.get("/S") == "/URI":
                links.append(str(action.get("/URI", "")))
    return {
        "page": number,
        "text": page.extract_text() or "",
        "links": links,
        "width_points": float(page.cropbox.width),
        "height_points": float(page.cropbox.height),
        "rotation": page.rotation,
    }


def extract(source: Path, target: Path, ctx: Context, *, pages: str, mode: str) -> int:
    reader = read_pdf(source)
    indexes = page_indexes(pages, len(reader.pages))
    with atomic_output(target, [source], ctx) as staged:
        if mode == "text":
            with staged.open("w", encoding="utf-8") as output:
                for done, index in enumerate(indexes):
                    ctx.update(done, len(indexes), f"Extracting page {index + 1}")
                    output.write(f"--- Page {index + 1} ---\n{reader.pages[index].extract_text() or ''}\n\n")
        else:
            metadata = {str(key): str(value) for key, value in (reader.metadata or {}).items()}
            fields = {name: str(field.get("/V", "")) for name, field in (reader.get_fields() or {}).items()}
            records = []
            with pdfplumber.open(source) as document:
                for done, index in enumerate(indexes):
                    ctx.update(done, len(indexes), f"Extracting page {index + 1}")
                    record = _page_record(reader.pages[index], index + 1)
                    record["tables"] = document.pages[index].extract_tables()
                    records.append(record)
            data = {"metadata": metadata, "fields": fields, "pages": records}
            if mode == "json":
                staged.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            elif mode == "bundle":
                with ZipFile(staged, "w", ZIP_DEFLATED) as archive:
                    attachments = []
                    for index, attachment in enumerate(reader.attachment_list, 1):
                        ctx.check()
                        name = f"attachments/item-{index:04}.bin"
                        archive.writestr(name, attachment.content)
                        attachments.append({"original_name": attachment.name, "entry": name})
                    data["attachments"] = attachments
                    for index in indexes:
                        for number, image in enumerate(reader.pages[index].images, 1):
                            ctx.check()
                            suffix = Path(image.name).suffix.lower()
                            if not re.fullmatch(r"\.[a-z0-9]{1,5}", suffix):
                                suffix = ".bin"
                            archive.writestr(f"images/page-{index + 1:04}-{number:03}{suffix}", image.data)
                    archive.writestr("document.json", json.dumps(data, indent=2, ensure_ascii=False))
            else:
                raise ToolError("Choose text, JSON or ZIP extraction.")
    return len(indexes)


def _markdown_cell(value: str | None) -> str:
    return (value or "").replace("\\", "\\\\").replace("|", r"\|").replace("\n", " ")


def markdown(source: Path, target: Path, ctx: Context, *, pages: str) -> int:
    read_pdf(source)
    with (
        pdfplumber.open(source) as document,
        atomic_output(target, [source], ctx) as staged,
        staged.open("w", encoding="utf-8") as output,
    ):
        indexes = page_indexes(pages, len(document.pages))
        for done, index in enumerate(indexes):
            ctx.update(done, len(indexes), f"Reading page {index + 1}")
            page = document.pages[index]
            output.write(f"\n## Page {index + 1}\n\n")
            table_regions = page.find_tables()
            chars = page.filter(
                lambda obj, table_regions=table_regions: (
                    not any(
                        table.bbox[0] <= obj.get("x0", -1) <= table.bbox[2]
                        and table.bbox[1] <= obj.get("top", -1) <= table.bbox[3]
                        for table in table_regions
                    )
                )
            )
            body_size = median(char.get("size", 12) for char in chars.chars) if chars.chars else 12
            blocks = []
            for line in chars.extract_text_lines():
                value = line["text"].strip()
                if not value:
                    continue
                size = max((char.get("size", 0) for char in line.get("chars", [])), default=body_size)
                if size > body_size * 1.23 and len(value) < 120:
                    value = "### " + value
                elif value.startswith(("• ", "· ")):
                    value = "- " + value[2:]
                blocks.append((line["top"], value + "\n\n"))
            for table in table_regions:
                rows = table.extract()
                if rows and rows[0]:
                    header = "| " + " | ".join(map(_markdown_cell, rows[0])) + " |"
                    separator = "| " + " | ".join(["---"] * len(rows[0])) + " |"
                    rest = ["| " + " | ".join(map(_markdown_cell, row)) + " |" for row in rows[1:]]
                    blocks.append((table.bbox[1], "\n".join([header, separator, *rest]) + "\n\n"))
            for _, block in sorted(blocks):
                output.write(block)
    return len(indexes)
