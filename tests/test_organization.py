from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from pypdf import PdfReader

from smartpdf.files import Cancelled, Context, ToolError, output_path, page_indexes, read_pdf
from smartpdf.tools import CATALOG


@pytest.mark.parametrize("value,expected", [("all", [0, 1, 2]), ("1,3,1", [0, 2]), (" 2 - 3 ", [1, 2])])
def test_ranges(value, expected):
    assert page_indexes(value, 3) == expected


@pytest.mark.parametrize("value", ["0", "4", "3-1", "1,,2", "-1", "1.5", "a"])
def test_invalid_ranges(value):
    with pytest.raises(ToolError):
        page_indexes(value, 3)


@pytest.mark.parametrize("method", ["append", "page-by-page"])
def test_merge_preserves_order_and_sources(run, samples, method):
    original = [source.read_bytes() for source in samples]
    target, pages = run("merge", reversed(samples), {"method": method})
    output = read_pdf(target)
    assert pages == len(output.pages) == 3
    assert "Charlie" in output.pages[0].extract_text()
    assert "Alpha" in output.pages[1].extract_text()
    assert float(output.pages[0].mediabox.width) == 360
    assert [source.read_bytes() for source in samples] == original


@pytest.mark.parametrize(
    "mode,value,expected",
    [("pages", "all", [1, 1]), ("ranges", "2;1-2", [1, 2]), ("groups", "2", [2]), ("size", "0.0009", [1, 1])],
)
def test_split_zip(run, samples, mode, value, expected):
    target, parts = run("split", samples[:1], {"mode": mode, "value": value})
    with ZipFile(target) as archive:
        assert archive.testzip() is None
        counts = [len(PdfReader(BytesIO(archive.read(name))).pages) for name in archive.namelist()]
    assert parts == len(expected)
    assert counts == expected


def test_extract_remove_and_reorder(run, samples):
    output, _ = run("extract-pages", samples[:1], {"pages": "2,1"})
    assert "Bravo" in read_pdf(output).pages[0].extract_text()
    output, _ = run("remove", samples[:1], {"pages": "1"})
    assert "Bravo" in read_pdf(output).pages[0].extract_text()
    with pytest.raises(ToolError, match="Keep at least one"):
        run("remove", samples[:1], {"pages": "1-2"})
    output, _ = run("organize", samples, {"order": "2:1;1:2,1,2"})
    assert [page.extract_text().split()[0] for page in read_pdf(output).pages] == [
        "Charlie",
        "Bravo",
        "Alpha",
        "Bravo",
    ]


def test_rotate_normalize_and_copy(run, samples):
    rotated, _ = run("rotate", samples[:1], {"pages": "1", "degrees": "270"})
    assert [page.rotation for page in read_pdf(rotated).pages] == [270, 0]
    normalized, _ = run("rotate", [rotated], {"mode": "normalize"}, filename="normalized.pdf")
    first = read_pdf(normalized).pages[0]
    assert first.rotation == 0 and float(first.mediabox.width) == 420
    copied, _ = run("copy", [normalized])
    assert copied.read_bytes() == normalized.read_bytes()


def test_protect_input_and_cancel_before_commit(tmp_path, samples):
    original = samples[0].read_bytes()
    alias = tmp_path / "alias.pdf"
    import os

    os.link(samples[0], alias)
    with pytest.raises(ToolError, match="different"):
        output_path(alias, samples)
    ctx = Context()
    ctx.progress = lambda *_: ctx.cancelled.set()
    target = tmp_path / "target.pdf"
    target.write_bytes(b"previous output")
    with pytest.raises(Cancelled):
        CATALOG["merge"].run(samples, target, {}, ctx)
    assert target.read_bytes() == b"previous output"
    assert samples[0].read_bytes() == original
    assert not list(Path(tmp_path).glob(".smartpdf-*"))


def test_invalid_input(tmp_path, run):
    invalid = tmp_path / "empty.pdf"
    invalid.touch()
    with pytest.raises(ToolError, match="No PDF header"):
        run("copy", [invalid])


def test_bookmark_split(run, samples):
    zipped, count = run("smart-split", samples[:1])
    with ZipFile(zipped) as archive:
        assert len(archive.namelist()) == count == 2
