"""One catalog defines the options for the desktop app and command line."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from . import convert, edit, external, extract, intelligence, optimize, organize, security
from .files import Context, ToolError, atomic_output, input_file, output_path

PDF = (".pdf",)
IMAGE = tuple(sorted(convert.IMAGE_SUFFIXES))
OFFICE = tuple(sorted(convert.OFFICE_SUFFIXES))


@dataclass(frozen=True)
class Option:
    name: str
    label: str
    default: str = ""
    kind: str = "text"
    choices: tuple[str, ...] = ()
    help: str = ""

    def parse(self, value: str):
        if self.kind == "boolean":
            if str(value).lower() in {"true", "1"}:
                return True
            if str(value).lower() in {"false", "0"}:
                return False
            raise ToolError(f"Set {self.label} to true or false.")
        if self.kind in {"integer", "float"}:
            try:
                return (int if self.kind == "integer" else float)(value)
            except (TypeError, ValueError) as exc:
                raise ToolError(f"Enter a number for {self.label}.") from exc
        if self.kind == "path":
            return Path(value) if value else None
        if self.choices and value not in self.choices:
            raise ToolError(f"Choose one of the available values for {self.label}.")
        return value


@dataclass(frozen=True)
class Tool:
    key: str
    title: str
    category: str
    description: str
    suffix: str
    handler: Callable
    options: tuple[Option, ...] = ()
    accepts: tuple[str, ...] = PDF
    minimum: int = 1
    maximum: int = 1

    def run(self, inputs: list[Path], target: Path, values: dict[str, str], ctx: Context):
        if not self.minimum <= len(inputs) <= self.maximum:
            if self.minimum == self.maximum:
                raise ToolError(f"Choose exactly {self.minimum} input file(s).")
            raise ToolError(f"Choose between {self.minimum} and {self.maximum} input files.")
        if target.suffix.lower() != self.suffix:
            raise ToolError(f"This tool saves a {self.suffix} file.")
        sources = [input_file(path) for path in inputs]
        if self.accepts and any(path.suffix.lower() not in self.accepts for path in sources):
            raise ToolError("One or more files have a type this tool does not accept.")
        if extra := values.keys() - {option.name for option in self.options}:
            raise ToolError(f"Unknown option: {sorted(extra)[0]}.")
        arguments = {option.name: option.parse(values.get(option.name, option.default)) for option in self.options}
        extra_sources = [input_file(value) for value in arguments.values() if isinstance(value, Path)]
        output_path(target, [*sources, *extra_sources])
        ctx.check()
        return self.handler(sources, target, ctx, **arguments)


def single(function, **fixed):
    def run(sources, target, ctx, **options):
        return function(sources[0], target, ctx, **fixed, **options)

    return run


def pick(name, label, first, *others, help=""):
    return Option(name, label, first, "choice", (first, *others), help)


def number(name, label, value, *, fractional=False):
    return Option(name, label, str(value), "float" if fractional else "integer")


def flag(name, label, default=False):
    return Option(name, label, str(default).lower(), "boolean")


def file_option(name, label):
    return Option(name, label, kind="path")


PAGES = Option("pages", "Pages", "all", help="Use all or ranges like 1,3-5.")
SELECT_PAGES = Option("pages", "Pages", help="Use ranges like 1,3-5.")
DPI = number("dpi", "Resolution (DPI)", 144)
AREA = Option(
    "area",
    "Page rectangle",
    "0.15,0.15,0.85,0.85",
    help="Drag on the preview or enter left, top, right, bottom as fractions.",
)
MODEL = Option("model", "Installed Ollama model", "gemma3:4b")
PASS = Option("password", "Password", kind="secret")
IMAGE_OPTIONS = (
    pick("paper", "Paper", "original", "a4", "letter"),
    pick("orientation", "Orientation", "auto", "portrait", "landscape"),
    number("margin", "Margin (pt)", 12, fractional=True),
)
OVERLAY = (
    PAGES,
    AREA,
    pick("kind", "Type", "text", "image", "rect", "line", "arrow", "highlight", "underline", "freehand"),
    Option("text", "Text or stroke points", kind="multiline"),
    file_option("image", "Image file"),
    number("size", "Font or stroke size", 24),
    Option("color", "Color", "#255a4b"),
    number("opacity", "Opacity", 1.0, fractional=True),
    number("angle", "Rotation (degrees)", 0, fractional=True),
    flag("behind", "Place behind original content"),
)


def _validate_workflow(raw: str) -> list[dict]:
    try:
        steps = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ToolError(f"Invalid workflow JSON at line {exc.lineno}.") from exc
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        raise ToolError("A workflow is an array of 1 to 12 steps.")
    allowed = {
        "merge",
        "image-pdf",
        "scan",
        "compress",
        "repair",
        "rotate",
        "crop",
        "extract-pages",
        "remove",
        "numbers",
        "watermark",
        "protect",
        "unlock",
        "ocr",
        "text",
        "markdown",
        "summary",
    }
    for step in steps:
        if not isinstance(step, dict) or not isinstance(step.get("tool"), str) or step["tool"] not in allowed:
            raise ToolError("A step names an unsupported workflow tool.")
        item = CATALOG[step["tool"]]
        settings = step.get("options", {})
        if not isinstance(settings, dict) or not all(
            isinstance(value, (str, int, float, bool)) for value in settings.values()
        ):
            raise ToolError("Each workflow step can have an options object with scalar values.")
        if settings.keys() - {option.name for option in item.options if option.kind not in {"secret", "path"}}:
            raise ToolError(
                "Workflow options must be recognized. File paths and passwords cannot be stored in a workflow."
            )
    return steps


_WORKFLOW_EXAMPLE = '[{"tool":"merge"},{"tool":"compress","options":{"level":"lossless"}}]'


def _workflow(_sources, target, ctx, *, preset, steps, password, configuration):
    if configuration:
        path = input_file(configuration)
        if path.stat().st_size > 256 * 1024:
            raise ToolError("Workflow files must be 256 KiB or smaller.")
        steps = path.read_text(encoding="utf-8-sig")
        preset = "custom"
    presets = {
        "merge-compress-protect": '[{"tool":"merge"},{"tool":"compress"},{"tool":"protect"}]',
        "merge-number-watermark": '[{"tool":"merge"},{"tool":"numbers"},'
        '{"tool":"watermark","options":{"text":"COPY"}}]',
        "scan-ocr-extract": '[{"tool":"scan"},{"tool":"ocr"},{"tool":"text"}]',
    }
    pipeline = _validate_workflow(steps if preset == "custom" else presets[preset])
    sources = list(_sources)
    records = []
    with TemporaryDirectory(prefix="smartpdf-flow-") as temp:
        for index, step in enumerate(pipeline, 1):
            ctx.update(index - 1, len(pipeline), f"Workflow step {index} of {len(pipeline)}")
            tool = CATALOG[step["tool"]]
            output = Path(temp) / f"step-{index}{tool.suffix}"
            options = {key: str(value) for key, value in step.get("options", {}).items()}
            if tool.key in {"protect", "unlock"}:
                options["password"] = password
            status = tool.run(sources, output, options, Context(ctx.cancelled))
            records.append({"tool": tool.key, "result": status})
            sources = [output]
        with atomic_output(target, _sources + ([configuration] if configuration else []), ctx) as staged:
            with ZipFile(staged, "w", ZIP_DEFLATED) as archive:
                archive.write(sources[0], "result" + sources[0].suffix)
                archive.writestr("workflow-report.json", json.dumps(records, indent=2))
    return len(pipeline)


def _save_workflow(sources, target, ctx, *, steps):
    pipeline = _validate_workflow(steps)
    with atomic_output(target, sources, ctx) as staged:
        staged.write_text(json.dumps(pipeline, indent=2), encoding="utf-8")
    return len(pipeline)


def _select_pages(source, target, ctx, *, pages, remove=False):
    if not pages.strip():
        raise ToolError("Enter at least one page or range.")
    return organize.select(source, target, ctx, pages=pages, remove=remove)


_SAMPLE_FORM = (
    '{"title":"Contact form","fields":[{"name":"name","type":"text"},{"name":"accepted","type":"checkbox"}]}'
)

TOOLS = (
    Tool(
        "merge",
        "Merge PDF",
        "Organize",
        "Combine documents in the order shown.",
        ".pdf",
        organize.merge,
        (pick("method", "Method", "append", "page-by-page"),),
        minimum=2,
        maximum=200,
    ),
    Tool(
        "split",
        "Split PDF",
        "Organize",
        "Save pages or groups as separate PDFs in one ZIP.",
        ".zip",
        single(organize.split),
        (
            pick("mode", "Split by", "pages", "groups", "ranges", "size"),
            Option(
                "value",
                "Pages, group size, ranges or MiB",
                "all",
                help="Examples: all, 3, 1-2;3-5, or 4.5 MiB as 4.5.",
            ),
        ),
    ),
    Tool(
        "remove",
        "Remove pages",
        "Organize",
        "Save a copy with selected pages omitted.",
        ".pdf",
        single(_select_pages, remove=True),
        (SELECT_PAGES,),
    ),
    Tool(
        "extract-pages",
        "Extract pages",
        "Organize",
        "Copy selected pages to one PDF.",
        ".pdf",
        single(_select_pages),
        (PAGES,),
    ),
    Tool(
        "organize",
        "Organize pages",
        "Organize",
        "Reorder, duplicate, omit or insert pages from several PDFs.",
        ".pdf",
        organize.organize,
        (Option("order", "Page order", help="Use 1:3,1;2:1-3;1:2 or reverse."),),
        maximum=100,
    ),
    Tool(
        "rotate",
        "Rotate PDF",
        "Organize",
        "Apply rotation or normalize the displayed orientation.",
        ".pdf",
        single(organize.rotate),
        (
            PAGES,
            pick("mode", "Mode", "rotate", "normalize", "portrait", "landscape"),
            number("degrees", "Degrees", 90),
        ),
    ),
    Tool(
        "copy",
        "Copy PDF",
        "Organize",
        "Save a byte-for-byte duplicate of a readable PDF.",
        ".pdf",
        single(organize.copy),
    ),
    Tool(
        "smart-split",
        "Split by bookmarks",
        "Organize",
        "Create a PDF per top-level bookmarked section.",
        ".zip",
        single(intelligence.smart_split),
    ),
    Tool(
        "compress",
        "Compress PDF",
        "Optimize",
        "Reduce file size and keep the smaller result.",
        ".pdf",
        single(optimize.compress),
        (pick("level", "Compression", "lossless", "low", "medium", "high"),),
    ),
    Tool(
        "repair",
        "Repair PDF",
        "Optimize",
        "Try qpdf structural recovery and verify the result.",
        ".pdf",
        single(optimize.repair),
    ),
    Tool(
        "crop",
        "Crop PDF",
        "Optimize",
        "Crop visible page bounds or trim white margins with auto.",
        ".pdf",
        single(optimize.crop),
        (PAGES, AREA),
    ),
    Tool(
        "image-pdf",
        "Images to PDF",
        "Convert",
        "Combine images with custom page sizing and margins.",
        ".pdf",
        convert.images_to_pdf,
        IMAGE_OPTIONS,
        IMAGE,
        maximum=300,
    ),
    Tool(
        "scan",
        "Scans to PDF",
        "Convert",
        "Clean up imported scans and straighten them by a set angle.",
        ".pdf",
        lambda sources, target, ctx, **options: convert.images_to_pdf(sources, target, ctx, scan=True, **options),
        (*IMAGE_OPTIONS, number("angle", "Deskew angle (degrees)", 0, fractional=True)),
        IMAGE,
        maximum=300,
    ),
    Tool(
        "office-pdf",
        "Office to PDF",
        "Convert",
        "Convert Word, Excel or PowerPoint through installed LibreOffice.",
        ".pdf",
        convert.office_to_pdf,
        accepts=OFFICE,
    ),
    Tool(
        "office-batch",
        "Office batch to PDF",
        "Convert",
        "Convert several Office documents and collect them in a ZIP.",
        ".zip",
        lambda sources, target, ctx: convert.office_to_pdf(sources, target, ctx, batch=True),
        accepts=OFFICE,
        maximum=100,
    ),
    Tool(
        "html-pdf",
        "HTML or web to PDF",
        "Convert",
        "Print local HTML or an explicitly allowed HTTPS page.",
        ".pdf",
        lambda sources, target, ctx, **options: external.html_pdf(
            sources[0] if sources else None, target, ctx, **options
        ),
        (
            Option("url", "HTTPS URL"),
            Option("html", "HTML source", kind="multiline"),
            flag("online", "Allow the HTTPS site"),
            pick("paper", "Paper", "A4", "Letter"),
            number("margin", "Margin (mm)", 12),
        ),
        (".html", ".htm"),
        minimum=0,
    ),
    Tool(
        "jpg",
        "PDF to JPG",
        "Convert",
        "Render pages to JPEG files inside a ZIP.",
        ".zip",
        single(convert.images_from_pdf, embedded=False),
        (PAGES, DPI, number("quality", "JPEG quality", 90)),
    ),
    Tool(
        "word",
        "PDF to Word",
        "Convert",
        "Reconstruct editable paragraphs, tables and images in DOCX.",
        ".docx",
        single(convert.pdf_to_word),
        (PAGES,),
    ),
    Tool(
        "slides",
        "PDF to PowerPoint",
        "Convert",
        "Create slides from rendered pages or editable text.",
        ".pptx",
        single(convert.pdf_to_slides),
        (PAGES, flag("editable", "Use editable text")),
    ),
    Tool(
        "excel",
        "PDF to Excel",
        "Convert",
        "Extract detected tables to an Excel workbook.",
        ".xlsx",
        single(convert.pdf_to_spreadsheet, csv_output=False),
        (PAGES,),
    ),
    Tool(
        "csv",
        "PDF tables to CSV",
        "Convert",
        "Export detected tables as UTF-8 CSV.",
        ".csv",
        single(convert.pdf_to_spreadsheet, csv_output=True),
        (PAGES,),
    ),
    Tool(
        "pdfa",
        "PDF to PDF/A",
        "Convert",
        "Create and validate archival PDF with Ghostscript and veraPDF.",
        ".pdf",
        single(external.archive_pdf),
        (number("level", "PDF/A level (1b, 2b or 3b)", 2),),
    ),
    Tool(
        "markdown",
        "PDF to Markdown",
        "Convert",
        "Extract page text, headings, lists and detected tables.",
        ".md",
        single(extract.markdown),
        (PAGES,),
    ),
    Tool(
        "edit",
        "Edit PDF",
        "Edit",
        "Add a text, image, drawing, or highlight overlay.",
        ".pdf",
        single(edit.overlay),
        OVERLAY,
    ),
    Tool(
        "watermark",
        "Watermark PDF",
        "Edit",
        "Place a rotated text or image watermark.",
        ".pdf",
        single(edit.overlay),
        (
            PAGES,
            AREA,
            pick("kind", "Watermark type", "text", "image"),
            Option("text", "Text", "COPY"),
            file_option("image", "Image file"),
            number("size", "Font size", 42),
            Option("color", "Color", "#455a52"),
            number("opacity", "Opacity", 0.24, fractional=True),
            number("angle", "Rotation (degrees)", 40, fractional=True),
            flag("behind", "Behind content"),
        ),
    ),
    Tool(
        "numbers",
        "Page numbers",
        "Edit",
        "Add numbered labels to selected pages.",
        ".pdf",
        single(edit.page_numbers),
        (
            PAGES,
            number("start", "Starting number", 1),
            Option("pattern", "Label format", "{n} / {total}"),
            pick("position", "Position", "center", "left", "right"),
            number("size", "Font size", 10),
            pick("font", "Font", "Helvetica", "Times-Roman", "Courier"),
        ),
    ),
    Tool(
        "create-form",
        "Create PDF form",
        "Edit",
        "Create text, checkbox, radio and dropdown fields from JSON.",
        ".pdf",
        lambda sources, target, ctx, **options: edit.create_form(target, ctx, **options),
        (Option("specification", "Form definition", _SAMPLE_FORM, "multiline"),),
        minimum=0,
        maximum=0,
    ),
    Tool(
        "fill-form",
        "Fill PDF form",
        "Edit",
        "Set AcroForm values and optionally flatten fields.",
        ".pdf",
        single(edit.fill_form),
        (
            Option("values", "Field values", '{"name":"Example"}', "multiline"),
            flag("flatten", "Flatten editable form fields"),
        ),
    ),
    Tool(
        "form-values",
        "Export form values",
        "Edit",
        "Export current AcroForm field values to JSON.",
        ".json",
        single(edit.form_values),
    ),
    Tool(
        "compare",
        "Compare PDFs",
        "Edit",
        "Export a side-by-side report of page and text differences.",
        ".html",
        edit.compare,
        (flag("visual", "Include visual comparisons", True),),
        minimum=2,
        maximum=2,
    ),
    Tool(
        "protect",
        "Protect PDF",
        "Security",
        "Set an AES-256 password and viewer permissions.",
        ".pdf",
        single(security.protect),
        (
            PASS,
            Option("owner_password", "Owner password (optional)", kind="secret"),
            flag("printing", "Permit printing", True),
            flag("copying", "Permit copying", True),
        ),
    ),
    Tool(
        "unlock",
        "Unlock PDF",
        "Security",
        "Remove password protection using a known password.",
        ".pdf",
        single(security.unlock),
        (PASS,),
    ),
    Tool(
        "sign",
        "Digitally sign PDF",
        "Security",
        "Add a signature with a PKCS#12 certificate and private key.",
        ".pdf",
        single(security.sign),
        (
            file_option("certificate", "PKCS#12 certificate (.pfx or .p12)"),
            PASS,
            Option("field", "Signature field", "Signature1"),
        ),
    ),
    Tool(
        "verify-signature",
        "Verify PDF signatures",
        "Security",
        "Check signed bytes and local certificate trust.",
        ".json",
        single(security.verify_signatures),
        (file_option("trust", "Optional trusted certificate (.pem or .der)"),),
    ),
    Tool(
        "redact",
        "Redact PDF",
        "Security",
        "Remove marked regions and rebuild pages from pixels without source metadata.",
        ".pdf",
        single(security.redact),
        (
            PAGES,
            Option(
                "area",
                "Page rectangles or emails",
                "",
                help="Drag on the preview, enter rectangles, or type emails.",
            ),
            number("dpi", "Resolution (DPI)", 240),
        ),
    ),
    Tool(
        "integrity",
        "File integrity",
        "Security",
        "Calculate or compare SHA-256 hashes.",
        ".json",
        security.integrity,
        (Option("expected", "Expected SHA-256"),),
        (),
        maximum=200,
    ),
    Tool(
        "ocr",
        "Searchable PDF",
        "Extract",
        "Add a Tesseract text layer while keeping the original page content.",
        ".pdf",
        single(external.ocr_pdf),
        (
            PAGES,
            number("dpi", "Resolution (DPI)", 300),
            Option("languages", "Languages", "eng"),
            flag("skip_text", "Skip pages with existing text", True),
        ),
    ),
    Tool(
        "text",
        "Extract text",
        "Extract",
        "Export selectable page text to UTF-8.",
        ".txt",
        single(extract.extract, mode="text"),
        (PAGES,),
    ),
    Tool(
        "extract-json",
        "Extract document data",
        "Extract",
        "Export text, metadata, links, forms and tables to JSON.",
        ".json",
        single(extract.extract, mode="json"),
        (PAGES,),
    ),
    Tool(
        "extract-bundle",
        "Export PDF contents",
        "Extract",
        "Export document data, images and attachments as ZIP.",
        ".zip",
        single(extract.extract, mode="bundle"),
        (PAGES,),
    ),
    Tool(
        "embedded",
        "Extract embedded images",
        "Extract",
        "Export original embedded images with generated names.",
        ".zip",
        single(convert.images_from_pdf, embedded=True, dpi=144, quality=90),
        (PAGES,),
    ),
    Tool(
        "summary",
        "Summarize document",
        "Intelligence",
        "Rank existing sentences and cite their original page numbers.",
        ".md",
        single(intelligence.summarize),
        (number("length", "Sentences per section", 8), flag("chapters", "Group by top-level bookmarks")),
    ),
    Tool(
        "search",
        "Search document",
        "Intelligence",
        "Rank passages by query term relevance and show page numbers.",
        ".json",
        single(intelligence.search),
        (Option("query", "Search terms"), number("limit", "Maximum passages", 8)),
    ),
    Tool(
        "ask",
        "Ask about a PDF",
        "Intelligence",
        "Send retrieved passages to an installed local Ollama model.",
        ".md",
        single(intelligence.ask),
        (Option("question", "Question", kind="multiline"), MODEL),
    ),
    Tool(
        "translate",
        "Translate PDF",
        "Intelligence",
        "Use a local Ollama model to create a text-based translated PDF.",
        ".pdf",
        single(intelligence.translate),
        (
            Option("language", "Target language", "English"),
            MODEL,
            file_option("font_file", "Optional TrueType font (.ttf)"),
        ),
    ),
    Tool(
        "workflow",
        "Run a workflow",
        "Automate",
        "Run operations in order and export the output and report.",
        ".zip",
        _workflow,
        (
            pick(
                "preset",
                "Workflow",
                "custom",
                "merge-compress-protect",
                "merge-number-watermark",
                "scan-ocr-extract",
            ),
            Option("steps", "Custom steps", _WORKFLOW_EXAMPLE, "multiline"),
            file_option("configuration", "Saved workflow (.json)"),
            PASS,
        ),
        (*PDF, *IMAGE),
        maximum=200,
    ),
    Tool(
        "save-workflow",
        "Save a workflow",
        "Automate",
        "Validate and save a reusable workflow definition.",
        ".json",
        _save_workflow,
        (Option("steps", "Custom steps", _WORKFLOW_EXAMPLE, "multiline"),),
        minimum=0,
        maximum=0,
    ),
)

CATALOG = {tool.key: tool for tool in TOOLS}
