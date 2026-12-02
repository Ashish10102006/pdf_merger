# Dependencies and distribution

`requirements.txt` pins the direct runtime dependencies verified with Python 3.13 on Windows. `requirements-dev.txt` adds pytest, Ruff and PyInstaller.

| Component | Role | License of the tested distribution |
| --- | --- | --- |
| pypdf | PDF objects, page operations, forms and encryption | BSD-3-Clause |
| pikepdf | qpdf-backed recovery and compression | MPL-2.0 |
| pypdfium2 | Native PDF rendering | BSD-3-Clause or Apache-2.0. PDFium and its dependencies have separate notices |
| Pillow | Image conversion and geometry | MIT-CMU |
| ReportLab | PDF generation, overlays and forms | BSD-style with separate bundled asset notices |
| pdfplumber and PDFMiner | Text layout and table extraction | MIT |
| python-docx, python-pptx, openpyxl | Editable Office output | MIT |
| pyHanko | Digital signatures | MIT |
| cryptography | AES and certificate primitives | Apache-2.0 or BSD-3-Clause |
| CustomTkinter | Desktop widgets | CC0-1.0 as declared by the tested package |
| Playwright | Chromium printing integration | Apache-2.0 with separate driver notices |
| PyInstaller | Windows build tool | GPL with the bootloader distribution exception |

The build collects the installed license texts in `dist/ThirdPartyNotices`. Keep the notices, `LICENSE.txt` and `SHA256SUMS.txt` with the executable when preparing a release. Preserve license and source notices for the bundled MPL-covered components. [pikepdf source](https://github.com/pikepdf/pikepdf), [pypdfium2 licensing](https://pypdfium2.readthedocs.io/en/stable/readme.html#licensing), [PyInstaller license](https://pyinstaller.org/en/stable/license.html).

Optional applications run as separate local processes or services. Install them directly from their maintainers. [LibreOffice](https://www.libreoffice.org/download/download-libreoffice/), [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html), [Ghostscript](https://www.ghostscript.com/releases/gsdnld.html), [veraPDF](https://docs.verapdf.org/install/), [Ollama](https://ollama.com/download).
