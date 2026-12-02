"""Measure merge time and Python allocations on reproducible synthetic documents."""

from __future__ import annotations

import argparse
import json
import platform
import tracemalloc
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from reportlab.pdfgen.canvas import Canvas

from smartpdf.files import Context, read_pdf
from smartpdf.organize import merge


def benchmark(pages_per_file: int) -> dict:
    measurements = []
    with TemporaryDirectory(prefix="smartpdf-bench-") as temporary:
        root = Path(temporary)
        inputs = [root / "first.pdf", root / "second.pdf"]
        for path in inputs:
            canvas = Canvas(str(path), pagesize=(360, 480), pageCompression=1, invariant=1)
            for page in range(1, pages_per_file + 1):
                canvas.drawString(36, 426, f"Synthetic benchmark page {page}")
                canvas.showPage()
            canvas.save()
        for method in ("append", "page-by-page"):
            output = root / f"{method}.pdf"
            tracemalloc.start()
            try:
                start = perf_counter()
                count = merge(inputs, output, Context(), method=method)
                duration = perf_counter() - start
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            assert count == len(read_pdf(output).pages) == pages_per_file * len(inputs)
            measurements.append(
                {
                    "method": method,
                    "output_pages": count,
                    "seconds": round(duration, 3),
                    "python_peak_mib": round(peak / 1024**2, 2),
                    "output_bytes": output.stat().st_size,
                }
            )
    return {
        "runtime": platform.python_version(),
        "platform": platform.system(),
        "pages_per_input": pages_per_file,
        "input_files": len(inputs),
        "results": measurements,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=250)
    args = parser.parse_args()
    if not 1 <= args.pages <= 2500:
        parser.error("--pages must be between 1 and 2500")
    print(json.dumps(benchmark(args.pages), indent=2))


if __name__ == "__main__":
    main()
