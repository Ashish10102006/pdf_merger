"""Serialize PDFium access and return images independent of native buffers."""

from contextlib import closing, contextmanager
from pathlib import Path
from threading import RLock

import pypdfium2 as pdfium
from PIL import Image

from .files import MAX_PAGES, ToolError, pdf_input

_PDFIUM_LOCK = RLock()


class Renderer:
    def __init__(self, document: pdfium.PdfDocument):
        self.document = document
        self.count = len(document)

    def page(self, index: int, *, dpi: int = 144, max_edge: int | None = None) -> Image.Image:
        if not 0 <= index < self.count:
            raise ToolError(f"Page {index + 1} is outside the document.")
        if not 36 <= dpi <= 600:
            raise ToolError("Choose a resolution between 36 and 600 DPI.")
        with _PDFIUM_LOCK, closing(self.document[index]) as page:
            width, height = page.get_size()
            if min(width, height) <= 0:
                raise ToolError("The selected page has invalid dimensions.")
            scale = dpi / 72
            if max_edge is not None:
                scale = min(scale, max_edge / max(width, height))
            if width * height * scale**2 > 40_000_000 or max(width, height) * scale > 15_000:
                raise ToolError("That page is too large to render at this resolution. Lower the DPI.")
            with closing(page.render(scale=scale)) as bitmap:
                return bitmap.to_pil().convert("RGB")


@contextmanager
def renderer(source: Path):
    path = pdf_input(source)
    try:
        with _PDFIUM_LOCK:
            document = pdfium.PdfDocument(path)
            render = Renderer(document)
    except pdfium.PdfiumError as exc:
        raise ToolError(f"Could not render {path.name}. Check whether it is encrypted or damaged.") from exc
    try:
        if not 1 <= render.count <= MAX_PAGES:
            raise ToolError("The PDF page count is outside the supported range.")
        yield render
    finally:
        with _PDFIUM_LOCK:
            document.close()
