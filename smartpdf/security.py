"""Password protection, signature validation, file integrity and redaction."""

from __future__ import annotations

import hmac
import json
import math
import re
import secrets
from pathlib import Path

import pdfplumber
from PIL import ImageDraw
from pypdf import PdfWriter
from pypdf.constants import UserAccessPermissions as Permission
from reportlab.pdfgen.canvas import Canvas

from .convert import add_image_page
from .files import (
    Context,
    ToolError,
    atomic_output,
    input_file,
    page_indexes,
    read_pdf,
    rectangle,
    save_pdf,
    sha256_file,
)
from .render import renderer


def protect(
    source: Path, target: Path, ctx: Context, *, password: str, owner_password: str, printing: bool, copying: bool
) -> int:
    if len(password) < 12 or len(password.encode("utf-8")) > 127 or len(set(password)) < 5:
        raise ToolError(
            "Use 12 or more characters with at least five distinct characters and at most 127 UTF-8 bytes."
        )
    if owner_password and (
        owner_password == password or len(owner_password) < 12 or len(owner_password.encode("utf-8")) > 127
    ):
        raise ToolError("Use a different owner password with 12 or more characters and at most 127 UTF-8 bytes.")
    writer = PdfWriter(clone_from=read_pdf(source))
    flags = Permission(0xFFFFFFFC)
    if not printing:
        flags &= ~(Permission.PRINT | Permission.PRINT_TO_REPRESENTATION)
    if not copying:
        flags &= ~Permission.EXTRACT
    writer.encrypt(
        password, owner_password or secrets.token_urlsafe(24), permissions_flag=flags, algorithm="AES-256"
    )
    save_pdf(writer, target, [source], ctx, len(writer.pages), password=password)
    return len(writer.pages)


def unlock(source: Path, target: Path, ctx: Context, *, password: str) -> int:
    reader = read_pdf(source, password)
    if not reader.is_encrypted:
        raise ToolError("The document has no password encryption.")
    writer = PdfWriter(clone_from=reader)
    save_pdf(writer, target, [source], ctx, len(writer.pages))
    return len(writer.pages)


def sign(source: Path, target: Path, ctx: Context, *, certificate: Path | None, password: str, field: str) -> int:
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers

    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,59}", field):
        raise ToolError("Use a signature field name such as Signature1.")
    if certificate is None:
        raise ToolError("Choose a PKCS#12 certificate file.")
    read_pdf(source)
    certificate = input_file(certificate)
    signer = signers.SimpleSigner.load_pkcs12(str(certificate), passphrase=password.encode("utf-8") or None)
    if signer is None:
        raise ToolError("The PKCS#12 certificate or its password could not be read.")
    with atomic_output(target, [source, certificate], ctx) as staged:
        with source.open("rb") as incoming, staged.open("wb") as outgoing:
            signers.sign_pdf(
                IncrementalPdfFileWriter(incoming),
                signers.PdfSignatureMetadata(field_name=field, md_algorithm="sha256"),
                signer,
                output=outgoing,
            )
        with staged.open("rb") as stream:
            from pyhanko.pdf_utils.reader import PdfFileReader

            signatures = PdfFileReader(stream).embedded_signatures
            if field not in {signature.field_name for signature in signatures}:
                raise ToolError("The signature field could not be verified in the output.")
    return len(signatures)


def verify_signatures(source: Path, target: Path, ctx: Context, *, trust: Path | None = None) -> int:
    from pyhanko.keys import load_cert_from_pemder
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    read_pdf(source)
    roots = [load_cert_from_pemder(str(input_file(trust)))] if trust else []
    context = ValidationContext(trust_roots=roots, allow_fetching=False)
    results = []
    with source.open("rb") as stream:
        for signature in PdfFileReader(stream).embedded_signatures:
            ctx.check()
            status = validate_pdf_signature(signature, signer_validation_context=context)
            results.append(
                {
                    "field": signature.field_name,
                    "cryptographically_valid": status.valid,
                    "signed_bytes_intact": status.intact,
                    "certificate_trusted": status.trusted,
                    "coverage": status.coverage.name,
                    "modification_level": getattr(status.modification_level, "name", None),
                    "overall_valid": status.bottom_line,
                }
            )
    with atomic_output(target, [source, *([trust] if trust else [])], ctx) as staged:
        staged.write_text(json.dumps({"signatures": results, "network_used": False}, indent=2), encoding="utf-8")
    return len(results)


def integrity(sources: list[Path], target: Path, ctx: Context, *, expected: str = "") -> int:
    expected = expected.strip().lower()
    if expected and (len(sources) != 1 or not re.fullmatch(r"[0-9a-f]{64}", expected)):
        raise ToolError("To check an expected SHA-256, choose one file and enter 64 hexadecimal characters.")
    records = []
    for index, source in enumerate(sources):
        ctx.update(index, len(sources), f"Hashing file {index + 1}")
        digest = sha256_file(source, ctx)
        records.append(
            {
                "file": source.name,
                "sha256": digest,
                "matches": hmac.compare_digest(digest, expected) if expected else None,
            }
        )
    with atomic_output(target, sources, ctx) as staged:
        staged.write_text(json.dumps({"files": records}, indent=2), encoding="utf-8")
    return len(records)


def _email_regions(source: Path, indexes: list[int], ctx: Context) -> dict[int, list[tuple]]:
    found = {}
    with pdfplumber.open(source) as pdf:
        for index in indexes:
            ctx.check()
            page = pdf.pages[index]
            if page.cropbox != page.mediabox:
                raise ToolError(
                    "Automatic redaction requires uncropped pages. Select a rectangle for this document."
                )
            matches = page.search(r"[\w.+\-]+@[\w.\-]+\.[A-Za-z]{2,}", regex=True) or []
            candidates = []
            for match in matches:
                x, y = page.bbox[:2]
                candidates.append(
                    (
                        max(0, (match["x0"] - x - 2) / page.width),
                        max(0, (match["top"] - y - 2) / page.height),
                        min(1, (match["x1"] - x + 2) / page.width),
                        min(1, (match["bottom"] - y + 2) / page.height),
                    )
                )
            if candidates:
                found[index] = candidates
    return found


def redact(source: Path, target: Path, ctx: Context, *, pages: str, area: str, dpi: int) -> int:
    reader = read_pdf(source)
    indexes = page_indexes(pages, len(reader.pages))
    if area.strip().lower() == "emails":
        regions = _email_regions(source, indexes, ctx)
    else:
        masks = [rectangle(item) for item in area.split(";")]
        regions = dict.fromkeys(indexes, masks)
    if not regions:
        raise ToolError("No email addresses were found in the selected pages.")
    with atomic_output(target, [source], ctx) as staged, renderer(source) as document:
        canvas = Canvas(str(staged), pageCompression=1, invariant=1)
        for index in range(document.count):
            ctx.update(index, document.count, f"Rebuilding redacted page {index + 1}")
            with document.page(index, dpi=dpi) as image:
                draw = ImageDraw.Draw(image)
                for left, top, right, bottom in regions.get(index, []):
                    draw.rectangle(
                        (
                            math.floor(left * image.width),
                            math.floor(top * image.height),
                            math.ceil(right * image.width),
                            math.ceil(bottom * image.height),
                        ),
                        fill="black",
                    )
                add_image_page(canvas, image, (image.width * 72 / dpi, image.height * 72 / dpi))
        canvas.save()
        output = read_pdf(staged)
        if len(output.pages) != len(reader.pages) or any(page.extract_text() for page in output.pages):
            raise ToolError("Redaction verification failed. The output was discarded.")
    return sum(map(len, regions.values()))
