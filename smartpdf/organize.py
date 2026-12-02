"""Operations that copy or rearrange PDF pages without rendering them."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZIP_DEFLATED, ZipFile

from pypdf import PdfReader, PdfWriter

from .files import Context, ToolError, atomic_output, page_indexes, read_pdf, save_pdf


def merge(sources: list[Path], target: Path, ctx: Context, *, method: str = "append") -> int:
    if len(sources) < 2:
        raise ToolError("Choose at least two PDFs to merge.")
    if method not in {"append", "page-by-page"}:
        raise ToolError("Choose append or page-by-page merging.")
    writer = PdfWriter()
    expected = 0
    for index, source in enumerate(sources, 1):
        ctx.update(index - 1, len(sources), f"Reading document {index} of {len(sources)}")
        reader = read_pdf(source)
        expected += len(reader.pages)
        if method == "append":
            if reader.get_fields():
                reader.add_form_topname(f"document_{index}")
            writer.append(reader)
        else:
            for page in reader.pages:
                ctx.check()
                writer.add_page(page)
    save_pdf(writer, target, sources, ctx, expected)
    return expected


def _selected_writer(reader: PdfReader, indexes: list[int], ctx: Context) -> PdfWriter:
    writer = PdfWriter()
    for position, index in enumerate(indexes, 1):
        ctx.update(position - 1, len(indexes), f"Copying page {position} of {len(indexes)}")
        writer.add_page(reader.pages[index])
    return writer


def select(source: Path, target: Path, ctx: Context, *, pages: str, remove: bool = False) -> int:
    reader = read_pdf(source)
    indexes = page_indexes(pages, len(reader.pages))
    if remove:
        excluded = set(indexes)
        indexes = [index for index in range(len(reader.pages)) if index not in excluded]
        if not indexes:
            raise ToolError("Keep at least one page in the document.")
    save_pdf(_selected_writer(reader, indexes, ctx), target, [source], ctx, len(indexes))
    return len(indexes)


def _split_groups(count: int, mode: str, value: str) -> list[list[int]]:
    if mode == "pages":
        return [[index] for index in page_indexes(value, count)]
    if mode == "groups":
        try:
            size = int(value)
        except ValueError as exc:
            raise ToolError("Enter a positive number of pages per group.") from exc
        if size < 1:
            raise ToolError("Enter a positive number of pages per group.")
        return [list(range(start, min(start + size, count))) for start in range(0, count, size)]
    if mode == "ranges":
        if not value.strip() or any(not group.strip() for group in value.split(";")):
            raise ToolError("Enter groups such as 1-3;4-7.")
        return [page_indexes(group, count) for group in value.split(";")]
    raise ToolError("Choose pages, groups, ranges, or size.")


def _size_groups(reader: PdfReader, limit: int, ctx: Context):
    """Yield likely-sized chunks, allowing a single page to exceed the target."""
    start, total = 0, len(reader.pages)
    while start < total:
        low, high = start + 1, total
        while low <= high:
            ctx.check()
            end = (low + high) // 2
            writer = PdfWriter()
            for index in range(start, end):
                ctx.check()
                writer.add_page(reader.pages[index])
            with BytesIO() as buffer:
                writer.write(buffer)
                size = buffer.tell()
            if size <= limit or end == start + 1:
                low = end + 1
            else:
                high = end - 1
        end = max(start + 1, high)
        yield list(range(start, end))
        start = end


def split(source: Path, target: Path, ctx: Context, *, mode: str, value: str) -> int:
    reader = read_pdf(source)
    if mode == "size":
        try:
            limit = int(float(value) * 1024 * 1024)
        except (ValueError, OverflowError) as exc:
            raise ToolError("Enter a positive approximate size in MiB.") from exc
        if limit < 1:
            raise ToolError("Enter a positive approximate size in MiB.")
        groups = _size_groups(reader, limit, ctx)
    else:
        groups = _split_groups(len(reader.pages), mode, value)
    count = 0
    with atomic_output(target, [source], ctx) as staged:
        with ZipFile(staged, "w", ZIP_DEFLATED) as archive:
            for count, indexes in enumerate(groups, 1):
                writer = _selected_writer(reader, indexes, ctx)
                with BytesIO() as buffer:
                    writer.write(buffer)
                    buffer.seek(0)
                    with archive.open(f"part-{count:04}.pdf", "w", force_zip64=True) as entry:
                        copyfileobj(buffer, entry)
        with ZipFile(staged) as archive:
            if len(archive.namelist()) != count or archive.testzip() is not None:
                raise ToolError("ZIP output failed verification.")
    return count


def organize(sources: list[Path], target: Path, ctx: Context, *, order: str) -> int:
    readers = [read_pdf(source) for source in sources]
    writer = PdfWriter()
    if order.strip().lower() == "reverse":
        selections = [(0, list(reversed(range(len(readers[0].pages)))))]
    elif not order.strip():
        selections = [(index, list(range(len(reader.pages)))) for index, reader in enumerate(readers)]
    else:
        selections = []
        for entry in order.split(";"):
            source, separator, pages = entry.partition(":")
            if not separator or not source.strip().isdigit() or not pages.strip():
                raise ToolError("Enter ordered groups like 1:3,1;2:1-3;1:2.")
            index = int(source) - 1
            if not 0 <= index < len(readers):
                raise ToolError("An entry refers to a PDF outside the input list.")
            selections.append((index, page_indexes(pages, len(readers[index].pages), repeat=True)))
    total = sum(len(indexes) for _, indexes in selections)
    done = 0
    for source, indexes in selections:
        for index in indexes:
            ctx.update(done, total, f"Arranging page {done + 1} of {total}")
            writer.add_page(readers[source].pages[index])
            done += 1
    save_pdf(writer, target, sources, ctx, total)
    return total


def rotate(source: Path, target: Path, ctx: Context, *, pages: str, mode: str, degrees: int = 90) -> int:
    reader = read_pdf(source)
    writer = PdfWriter(clone_from=reader)
    indexes = page_indexes(pages, len(writer.pages))
    if degrees not in {90, 180, 270}:
        raise ToolError("Rotation must be 90, 180, or 270 degrees.")
    for index in indexes:
        ctx.check()
        page = writer.pages[index]
        if mode == "rotate":
            page.rotate(degrees)
        elif mode == "normalize":
            page.transfer_rotation_to_content()
        elif mode in {"portrait", "landscape"}:
            is_landscape = float(page.cropbox.width) > float(page.cropbox.height)
            if page.rotation % 180:
                is_landscape = not is_landscape
            if is_landscape != (mode == "landscape"):
                page.rotate(90)
        else:
            raise ToolError("Choose rotate, normalize, portrait, or landscape.")
    save_pdf(writer, target, [source], ctx, len(writer.pages))
    return len(indexes)


def copy(source: Path, target: Path, ctx: Context) -> int:
    count = len(read_pdf(source).pages)
    with atomic_output(target, [source], ctx) as staged:
        with source.open("rb") as data, staged.open("wb") as output:
            while chunk := data.read(1024 * 1024):
                ctx.check()
                output.write(chunk)
    return count
