"""Bounded integrations with Chromium, Tesseract, Ghostscript and veraPDF."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from shutil import copyfile, which
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from PIL import ImageCms
from pypdf import PdfWriter, Transformation

from .files import (
    Context,
    ToolError,
    atomic_output,
    executable,
    input_file,
    page_indexes,
    read_pdf,
    run_process,
    save_pdf,
)
from .render import renderer


def html_pdf(
    source: Path | None,
    target: Path,
    ctx: Context,
    *,
    url: str = "",
    html: str = "",
    online: bool = False,
    paper: str = "A4",
    margin: int = 12,
) -> int:
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright

    if paper not in {"A4", "Letter"} or not 0 <= margin <= 50:
        raise ToolError("Choose A4 or Letter and margins between 0 and 50 mm.")
    if url:
        destination = urlsplit(url)
        if not online or destination.scheme != "https" or not destination.hostname or destination.username:
            raise ToolError("Enter a public HTTPS URL and enable network access for it.")
    elif source is not None:
        source = input_file(source)
        if source.stat().st_size > 8 * 1024 * 1024:
            raise ToolError("Local HTML must be 8 MiB or smaller.")
        html = source.read_text(encoding="utf-8-sig")
    if not url and not html.strip():
        raise ToolError("Enter HTML or choose a local HTML file.")

    origin = "https://smartpdf.invalid/"

    def route_request(route):
        candidate = urlsplit(route.request.url)
        if not url and route.request.url == origin and route.request.is_navigation_request():
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
        elif url and candidate.scheme == "https" and candidate.netloc == destination.netloc:
            try:
                response = route.fetch(max_redirects=0, timeout=8_000)
                if 300 <= response.status < 400 and (location := response.headers.get("location")):
                    next_url = urlsplit(urljoin(route.request.url, location))
                    if next_url.scheme != "https" or next_url.netloc != destination.netloc:
                        route.abort()
                        return
                route.fulfill(response=response)
            except BrowserError:
                route.abort()
        else:
            route.abort()

    with atomic_output(target, [source] if source else [], ctx) as staged:
        try:
            with sync_playwright() as playwright:
                try:
                    browser = playwright.chromium.launch(channel="msedge", chromium_sandbox=True, timeout=9_000)
                except BrowserError:
                    try:
                        browser = playwright.chromium.launch(
                            channel="chrome", chromium_sandbox=True, timeout=9_000
                        )
                    except BrowserError:
                        browser = playwright.chromium.launch(chromium_sandbox=True, timeout=9_000)
                session = browser.new_context(
                    java_script_enabled=bool(url), service_workers="block", accept_downloads=False
                )
                session.route("**/*", route_request)
                session.route_web_socket("**/*", lambda socket: socket.close())
                page = session.new_page()
                page.goto(url or origin, wait_until="load", timeout=25_000)
                ctx.check()
                borders = dict.fromkeys(("top", "right", "bottom", "left"), f"{margin}mm")
                page.pdf(path=staged, format=paper, margin=borders, print_background=True)
                browser.close()
        except BrowserError as exc:
            raise ToolError(
                "HTML rendering failed. Check the page and install Edge, Chrome or Playwright Chromium."
            ) from exc
        return len(read_pdf(staged).pages)


def ocr_pdf(
    source: Path, target: Path, ctx: Context, *, pages: str, dpi: int, languages: str, skip_text: bool
) -> int:
    program = executable(
        ("tesseract",),
        [
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR/tesseract.exe",
        ],
    )
    if program is None:
        raise ToolError("Install Tesseract OCR and the chosen language packs.")
    if not re.fullmatch(r"[a-zA-Z0-9_]+(?:\+[a-zA-Z0-9_]+)*", languages):
        raise ToolError("Enter language codes like eng or eng+hin.")
    reader = read_pdf(source)
    writer = PdfWriter(clone_from=reader)
    indexes = page_indexes(pages, len(reader.pages))
    recognized = 0
    with tempfile.TemporaryDirectory(prefix="smartpdf-ocr-") as temp, renderer(source) as document:
        base = Path(temp)
        image_path, layer = base / "page.png", base / "text"
        for done, index in enumerate(indexes):
            ctx.update(done, len(indexes), f"Recognizing page {index + 1}")
            if skip_text and (reader.pages[index].extract_text() or "").strip():
                continue
            with document.page(index, dpi=dpi) as image:
                image.save(image_path, dpi=(dpi, dpi))
            layer.with_suffix(".pdf").unlink(missing_ok=True)
            run_process(
                [
                    program,
                    str(image_path),
                    str(layer),
                    "-l",
                    languages,
                    "--dpi",
                    str(dpi),
                    "-c",
                    "textonly_pdf=1",
                    "pdf",
                ],
                ctx,
                timeout=120,
            )
            text_page = read_pdf(layer.with_suffix(".pdf")).pages[0]
            page = writer.pages[index]
            page.transfer_rotation_to_content()
            box = page.cropbox
            transform = (
                Transformation()
                .scale(
                    float(box.width) / float(text_page.mediabox.width),
                    float(box.height) / float(text_page.mediabox.height),
                )
                .translate(float(box.left), float(box.bottom))
            )
            page.merge_transformed_page(text_page, transform)
            recognized += 1
    save_pdf(writer, target, [source], ctx, len(reader.pages))
    return recognized


def _ghostscript() -> str | None:
    root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "gs"
    return executable(("gswin64c", "gswin32c", "gs"), sorted(root.glob("gs*/bin/gswin64c.exe"), reverse=True))


def _verapdf() -> str | None:
    return executable(("verapdf",)) or (which("verapdf.bat") if os.name == "nt" else None)


def archive_pdf(source: Path, target: Path, ctx: Context, *, level: int) -> int:
    if level not in {1, 2, 3}:
        raise ToolError("Choose PDF/A-1b, PDF/A-2b or PDF/A-3b.")
    ghostscript = _ghostscript()
    verify = _verapdf()
    if ghostscript is None or verify is None:
        raise ToolError("PDF/A conversion requires Ghostscript and the veraPDF CLI on PATH.")
    count = len(read_pdf(source).pages)
    with tempfile.TemporaryDirectory(prefix="smartpdf-pdfa-") as temporary:
        root = Path(temporary)
        candidate = root / "candidate.pdf"
        profile = root / "sRGB.icc"
        profile.write_bytes(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
        # The definition uses a fixed relative name within the isolated conversion directory.
        definition = root / "intent.ps"
        definition.write_text(
            "[/Title (SmartPDF archival document) /DOCINFO pdfmark\n"
            "[/_objdef {icc} /type /stream /OBJ pdfmark\n"
            "[{icc} << /N 3 >> /PUT pdfmark\n"
            "[{icc} (sRGB.icc) (r) file /PUT pdfmark\n"
            "[/_objdef {intent} /type /dict /OBJ pdfmark\n"
            "[{intent} << /Type /OutputIntent /S /GTS_PDFA1 /DestOutputProfile {icc} "
            "/OutputConditionIdentifier (sRGB) >> /PUT pdfmark\n"
            "[{Catalog} << /OutputIntents [ {intent} ] >> /PUT pdfmark\n",
            encoding="ascii",
        )
        with atomic_output(target, [source], ctx) as staged:
            run_process(
                [
                    ghostscript,
                    "-dSAFER",
                    "-dBATCH",
                    "-dNOPAUSE",
                    f"-dPDFA={level}",
                    "-dPDFACompatibilityPolicy=2",
                    "-sColorConversionStrategy=RGB",
                    "-sDEVICE=pdfwrite",
                    f"--permit-file-read={profile}",
                    "--permit-file-read=sRGB.icc",
                    "-sOutputFile=candidate.pdf",
                    str(definition),
                    str(source.resolve()),
                ],
                ctx,
                workdir=root,
            )
            # A Windows batch launcher receives only fixed arguments and a fixed filename.
            result = run_process(
                [verify, "--format", "xml", "--flavour", f"{level}b", "candidate.pdf"], ctx, workdir=root
            )
            try:
                report = ElementTree.fromstring(result)
            except ElementTree.ParseError as exc:
                raise ToolError("veraPDF did not return a readable validation report.") from exc
            compliant = any(
                node.tag.rsplit("}", 1)[-1] == "validationReport" and node.get("isCompliant") == "true"
                for node in report.iter()
            )
            if not compliant or len(read_pdf(candidate).pages) != count:
                raise ToolError("The output failed PDF/A validation.")
            copyfile(candidate, staged)
    return count
