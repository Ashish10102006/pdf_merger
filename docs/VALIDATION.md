# Validation record

Tested on Windows 11 x64 with Python 3.13.17 on December 2, 2026. Tests used generated documents, images and temporary certificates.

| Check | Observed result |
| --- | --- |
| Core pytest suite | 41 passed. Confirmed merge order, mixed rotations, page limits, structural repair, crop, compression, image and Office exports, forms, AES-256, PKCS#12 signing, redaction and workflows. |
| External integration suite | Local HTML-to-PDF passed with installed Chromium. LibreOffice, Tesseract, and Ghostscript plus veraPDF were unavailable for the three remaining integration cases. |
| Local model paths | Q&A and translation output passed with synthetic model responses. A live Ollama model was unavailable for this run. |
| Source desktop smoke test | Constructed all 47 tool screens, merged two pages, and rendered a page with PDFium. |
| Packaged Windows smoke test | Verified the release ZIP and executable SHA-256 checksums. Launched the extracted v1.0.0 executable, constructed all 47 screens, merged two pages, and rendered an 84 × 100 preview. Exit code 0. |
| Ruff | Lint checks passed. |
| Dependency checks | `pip check` passed. A release-specific PyPI lookup returned no active advisories for the 40 installed runtime packages. |
| Repository checks | Documentation links resolved and the source inventory had no matching GitHub token or private key patterns. |
| Visual check | Rendered the synthetic document before and after redaction. The email was covered, the surrounding line remained visible, and the redacted PDF contained fresh image pages. |

The final suite reported **42 passed and 3 skipped**. The standalone executable test passed outside the managed shell after the managed shell run timed out.

The signature test emitted a third-party deprecation warning from pyHanko through cryptography. The test exercised an RSA certificate and passed.

![Synthetic document before redaction on the left and after redaction on the right](redaction-example.png)

## Reproduce the demo

```powershell
.\.venv\Scripts\python.exe -m scripts.demo --output build\demo
.\.venv\Scripts\python.exe -m smartpdf --tool merge -i build\demo\intro.pdf -i build\demo\appendix.pdf -o build\demo\combined.pdf
.\.venv\Scripts\python.exe -m smartpdf --tool redact -i build\demo\combined.pdf -o build\demo\redacted.pdf --set area=emails
```

## Measured merge benchmark

One run on two synthetic 250-page text PDFs. Timing includes writing and page-count validation. The peak is Python-tracked allocation and excludes native library memory.

| Method | Output pages | Time | Python peak | Output bytes |
| --- | --- | --- | --- | --- |
| Append | 500 | 1.005 s | 8.06 MiB | 230,277 |
| Page-by-page | 500 | 0.859 s | 7.88 MiB | 230,214 |

```powershell
.\.venv\Scripts\python.exe -m scripts.benchmark --pages 250
```

## Remaining roadmap work

- [ ] Verify LibreOffice conversion, OCR, PDF/A, and real Ollama inference with the optional engines installed.
- [ ] Test the Windows executable on a second machine without Python installed.
- [ ] Add direct scanner or camera capture, perspective correction, embedding-based search, and layout-preserving translation.
- [ ] Practice the walkthrough and interview questions with the actual project. Record personal contributions after review and practice.
