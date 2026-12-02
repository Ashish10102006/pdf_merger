# SmartPDF Toolkit

SmartPDF Toolkit is a Windows desktop application for organizing, converting, and securing documents. The core tools run locally. The app offers a visual workspace, a repeatable command-line interface, and saved workflows.

## Quick start

Download `SmartPDF-Toolkit-Windows.zip` from the latest GitHub release, extract the entire folder, and double-click `SmartPDF-Toolkit.exe`. The Windows x64 package includes Python, the core PDF libraries, and their license notices. [GitHub releases](https://github.com/Ashish10102006/pdf_merger/releases/latest)

To run from source using Python 3.13 on Windows, open PowerShell in this directory.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m smartpdf
```

For a first merge, choose **Merge PDF**, add two files, drag rows to set their order, and choose **Save PDF**. The preview follows the selected file. For page-level ordering, use **Organize pages** and open the thumbnail editor.

## Tools

| Area | What you can do |
| --- | --- |
| Organize | Merge by append or page-by-page. Split by pages, ranges, group length, approximate size, or bookmarks. Extract, remove, rotate, reorder, duplicate and copy pages. |
| Optimize | Compress PDF streams and eligible images, repair structural damage, crop to a rectangle or trim margins. |
| Convert | Images, scans, Office documents, and HTML to PDF. PDF to JPG, Word, PowerPoint, Excel, CSV, Markdown, and validated PDF/A. |
| Edit | Add text, images, shapes, lines, highlights, watermarks, and page numbers. Create, fill, export, and flatten AcroForms. Compare PDFs side by side. |
| Security | AES-256 password protection, authorized unlocking, PKCS#12 digital signatures, offline signature checks, raster redaction, and SHA-256 verification. Add a handwritten signature image through **Edit PDF**. |
| Extract | Export text, document metadata, links, form values, tables, embedded images, and attachments. Add a searchable text layer with Tesseract. |
| Intelligence | Extractive summaries with source pages, ranked passage search, and optional local model Q&A and translation. |
| Automate | Run presets or reusable JSON workflows and export the result with a workflow report. |

## Optional integrations

- **Office to PDF** uses LibreOffice. Spreadsheet conversion uses the workbook’s saved print settings.
- **Searchable PDF** uses Tesseract and its installed language data. Enter codes such as `eng` or `eng+hin`.
- **PDF/A** needs Ghostscript and veraPDF. The tool publishes an output only after veraPDF reports compliance.
- **HTML or web to PDF** uses installed Microsoft Edge, Chrome, or Playwright Chromium. Local HTML supports inline CSS and embedded data assets. HTTPS navigation requires the **Allow the HTTPS site** option.
- **Ask about a PDF** and **Translate PDF** use a model already installed in Ollama on `127.0.0.1`. Performance depends on the model and hardware. Installations and model downloads are separate from document processing.

## Command-line examples

```powershell
.\.venv\Scripts\python.exe -m smartpdf --list
.\.venv\Scripts\python.exe -m smartpdf --describe split
.\.venv\Scripts\python.exe -m smartpdf --tool merge -i .\chapter-1.pdf -i .\chapter-2.pdf -o .\combined.pdf
.\.venv\Scripts\python.exe -m smartpdf --tool split -i .\combined.pdf -o .\parts.zip --set 'mode=ranges' --set 'value=1-2;3-4'
```

For passwords, use `--secret password` to enter the value at a prompt. `--set` works for regular options.

## Test and build

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -ra
.\.venv\Scripts\python.exe -m ruff check smartpdf scripts tests main.py
.\.venv\Scripts\python.exe scripts\build_windows.py
```

The build writes the executable, portable ZIP, and SHA-256 checksums under `dist/`. Use `--output-dir dist/release` to build into a different directory while the original executable is open.

See the [user guide](docs/USER_GUIDE.md), [architecture and threat model](docs/ARCHITECTURE.md), [dependency licenses](docs/DEPENDENCIES.md), [verification record](docs/VALIDATION.md), and [interview guide](docs/INTERVIEW.md).
