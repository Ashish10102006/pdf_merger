"""Validate inputs, coordinate cancellation and publish complete outputs."""

from __future__ import annotations

import ctypes
import hashlib
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
from threading import Event

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError

MAX_INPUT_BYTES = 1024**3
MAX_PAGES = 25_000


class ToolError(ValueError):
    """A document or option could not be processed."""


class Cancelled(ToolError):
    """The user cancelled the operation before its output was published."""


@dataclass
class Context:
    cancelled: Event = field(default_factory=Event)
    progress: Callable[[int, int, str], None] = lambda *_: None

    def check(self) -> None:
        if self.cancelled.is_set():
            raise Cancelled("Operation cancelled.")

    def update(self, done: int, total: int, message: str) -> None:
        self.check()
        self.progress(done, total, message)


def input_file(path: Path) -> Path:
    try:
        path = path.resolve(strict=True)
        if not path.is_file():
            raise ToolError(f"Choose a file: {path.name}")
        if path.stat().st_size > MAX_INPUT_BYTES:
            raise ToolError(f"File exceeds the 1 GiB input limit: {path.name}")
    except FileNotFoundError as exc:
        raise ToolError(f"File not found: {path.name}") from exc
    return path


def pdf_input(path: Path, *, require_header: bool = True) -> Path:
    path = input_file(path)
    if require_header:
        with path.open("rb") as stream:
            if not re.search(rb"%PDF-[12]\.\d", stream.read(1024)):
                raise ToolError(f"No PDF header found in {path.name}.")
    return path


def read_pdf(path: Path, password: str | None = None) -> PdfReader:
    path = pdf_input(path)
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            if password is None:
                raise ToolError(f"{path.name} is encrypted. Use Unlock PDF first.")
            if not reader.decrypt(password):
                raise ToolError("The PDF password is incorrect.")
        count = len(reader.pages)
    except PdfReadError as exc:
        raise ToolError(f"Could not read {path.name}. Try Repair PDF.") from exc
    if not 1 <= count <= MAX_PAGES:
        raise ToolError(f"Expected a document with 1 to {MAX_PAGES:,} pages.")
    return reader


def output_path(target: Path, sources: Sequence[Path]) -> Path:
    if target.is_symlink():
        raise ToolError("Choose an output path that is not a symbolic link.")
    target = target.resolve()
    if not target.parent.is_dir():
        raise ToolError("The output folder does not exist.")
    if target.exists() and not target.is_file():
        raise ToolError("Choose a file for your output.")
    for source in sources:
        source = source.resolve(strict=True)
        if target == source or (target.exists() and target.samefile(source)):
            raise ToolError("Choose an output file different from every input file.")
    return target


@contextmanager
def atomic_output(target: Path, sources: Sequence[Path], ctx: Context) -> Iterator[Path]:
    """Stage in the same directory so publishing is a single rename."""
    ctx.check()
    target = output_path(target, sources)
    with NamedTemporaryFile(
        dir=target.parent, prefix=".smartpdf-", suffix=target.suffix, delete=False
    ) as temporary:
        staged = Path(temporary.name)
    try:
        yield staged
        ctx.check()
        if staged.stat().st_size == 0:
            raise ToolError("The operation produced an empty file.")
        output_path(target, sources)
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)


def save_pdf(
    writer: PdfWriter,
    target: Path,
    sources: Sequence[Path],
    ctx: Context,
    expected_pages: int,
    *,
    password: str | None = None,
) -> None:
    with atomic_output(target, sources, ctx) as staged:
        with staged.open("wb") as stream:
            writer.write(stream)
        if len(read_pdf(staged, password).pages) != expected_pages:
            raise ToolError("Output verification found a different page count.")


def page_indexes(expression: str, count: int, *, repeat: bool = False) -> list[int]:
    """Translate one-based page numbers and inclusive ranges into indexes."""
    if not expression.strip() or expression.strip().lower() == "all":
        return list(range(count))
    indexes: list[int] = []
    for token in expression.split(","):
        match = re.fullmatch(r"\s*([0-9]{1,6})(?:\s*-\s*([0-9]{1,6}))?\s*", token)
        if not match:
            raise ToolError("Enter page numbers and ranges like 1,3-5,8.")
        first = int(match[1])
        last = int(match[2] or match[1])
        if not 1 <= first <= last <= count:
            raise ToolError(f"Page range {token.strip()} is outside 1 to {count} or reversed.")
        if len(indexes) + last - first + 1 > MAX_PAGES:
            raise ToolError(f"Page selections are limited to {MAX_PAGES:,} pages.")
        indexes.extend(range(first - 1, last))
    return indexes if repeat else list(dict.fromkeys(indexes))


def rectangle(value: str) -> tuple[float, float, float, float]:
    """Read a rectangle expressed as fractions of the displayed page."""
    try:
        left, top, right, bottom = map(float, value.split(","))
    except ValueError as exc:
        raise ToolError("Use four values: left, top, right, bottom.") from exc
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ToolError("The rectangle must have positive area with coordinates from 0 to 1.")
    return left, top, right, bottom


def sha256_file(path: Path, ctx: Context) -> str:
    digest = hashlib.sha256()
    with input_file(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            ctx.check()
            digest.update(chunk)
    return digest.hexdigest()


def executable(names: Sequence[str], common: Sequence[Path] = ()) -> str | None:
    from shutil import which

    for name in names:
        if candidate := which(name):
            if os.name != "nt" or Path(candidate).suffix.lower() in {".exe", ".com"}:
                return candidate
    return next((str(candidate) for candidate in common if candidate.is_file()), None)


def run_process(args: Sequence[str], ctx: Context, *, timeout: float = 300, workdir: Path | None = None) -> bytes:
    """Run a fixed program without shell interpolation or inherited stdin."""
    from time import monotonic

    with TemporaryFile() as output:
        dll_directory = getattr(sys, "_MEIPASS", None) if os.name == "nt" else None
        if dll_directory is not None:
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:
            process = subprocess.Popen(
                args,
                cwd=workdir,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        finally:
            if dll_directory is not None:
                ctypes.windll.kernel32.SetDllDirectoryW(dll_directory)
        with process:
            start = monotonic()
            try:
                while process.poll() is None:
                    ctx.check()
                    if monotonic() - start > timeout:
                        raise ToolError("The external program reached its time limit.")
                    ctx.cancelled.wait(0.1)
                ctx.check()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        output.seek(0)
        if process.returncode:
            raise ToolError(f"{Path(args[0]).name} exited with code {process.returncode}.")
        return output.read(1024 * 1024)
