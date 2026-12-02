"""Build the Windows application and package it with its dependency notices."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as metadata
import sys
from pathlib import Path
from shutil import copy2
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from PIL import Image, ImageDraw
from PyInstaller.__main__ import run as pyinstaller

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def make_icon(target: Path) -> None:
    target.parent.mkdir(exist_ok=True)
    image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    ink = ImageDraw.Draw(image)
    ink.rounded_rectangle((8, 8, 248, 248), radius=56, fill="#164d3e")
    ink.rounded_rectangle((73, 46, 142, 187), radius=16, fill="#85d6b8")
    ink.polygon([(104, 70), (157, 70), (191, 103), (191, 207), (104, 207)], fill="#f8fbf8")
    ink.polygon([(157, 70), (157, 103), (191, 103)], fill="#cce7d8")
    for row, length in ((128, 44), (148, 54), (168, 36)):
        ink.rounded_rectangle((119, row, 119 + length, row + 6), radius=3, fill="#206950")
    image.save(target, sizes=[(size, size) for size in (16, 24, 32, 48, 64, 128, 256)])


def notices(directory: Path) -> None:
    output = directory / "ThirdPartyNotices"
    output.mkdir(exist_ok=True)
    copy2(ROOT / "LICENSE", directory / "LICENSE.txt")
    copy2(ROOT / "docs" / "DEPENDENCIES.md", output / "DEPENDENCIES.md")
    for dist in metadata.distributions():
        name = dist.metadata.get("Name")
        if not name:
            continue
        for relative in dist.files or ():
            filename = relative.name.casefold()
            if not filename.startswith(("license", "licence", "copying", "notice", "thirdparty")):
                continue
            source = dist.locate_file(relative)
            if source.is_file():
                target = output / name / Path(*[part for part in relative.parts if part != ".."])
                target.parent.mkdir(parents=True, exist_ok=True)
                copy2(source, target)
    runtime = Path(sys.base_prefix)
    for item in [runtime / "LICENSE.txt", *sorted((runtime / "tcl").glob("*/license.terms"))]:
        if item.is_file():
            target = output / "Python" / item.relative_to(runtime)
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(item, target)


def write_release(binary: Path) -> Path:
    directory = binary.parent
    checksum_file = directory / "SHA256SUMS.txt"
    with binary.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    checksum_file.write_text(f"{checksum}  {binary.name}\n", encoding="ascii")

    archive = directory / "SmartPDF-Toolkit-Windows.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as package:
        package.write(binary, binary.name, compress_type=ZIP_STORED)
        package.write(checksum_file, checksum_file.name)
        package.write(directory / "LICENSE.txt", "LICENSE.txt")
        for item in sorted((directory / "ThirdPartyNotices").rglob("*")):
            if item.is_file():
                package.write(item, item.relative_to(directory).as_posix())
    with archive.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{checksum}  {archive.name}\n", encoding="ascii")
    return archive


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Build the Windows executable using Python on Windows.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DIST, help="output directory (default: dist)")
    directory = parser.parse_args().output_dir.resolve()
    icon = ROOT / "assets" / "smartpdf.ico"
    make_icon(icon)
    args = [
        str(ROOT / "main.py"),
        "--name",
        "SmartPDF-Toolkit",
        "--onefile",
        "--windowed",
        "--noconfirm",
        "--distpath",
        str(directory),
        "--workpath",
        str(ROOT / "build" / "pyinstaller"),
        "--specpath",
        str(ROOT / "build"),
        "--icon",
        str(icon),
        "--version-file",
        str(ROOT / "packaging" / "windows-version.txt"),
        "--add-data",
        f"{icon}:assets",
        "--collect-data",
        "customtkinter",
        "--collect-data",
        "reportlab",
        "--collect-all",
        "pypdfium2_raw",
        "--collect-all",
        "playwright",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "IPython",
        "--exclude-module",
        "matplotlib",
    ]
    pyinstaller(args)
    notices(directory)
    binary = directory / "SmartPDF-Toolkit.exe"
    archive = write_release(binary)
    print(f"Built {binary} ({binary.stat().st_size:,} bytes)")
    print(f"Packaged {archive} ({archive.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
