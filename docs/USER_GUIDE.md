# Using SmartPDF Toolkit

## Choose files and preview pages

Use the sidebar search to find a tool. Add documents with **Add files** or `Ctrl+O`. Drag input rows to reorder them. Select a row to preview it and use the page arrows or zoom controls. `Ctrl+Enter` opens the output dialog. Each operation writes to a separate output path. The chooser asks before replacing an existing output file.

Page numbering starts at 1. Enter `2,5-7` for page 2 and pages 5 through 7. Enter `all` for the full document. In tools with a **Page rectangle** option, dragging a rectangle on the preview fills fractions of the visible page. Enter `auto` in **Crop PDF** to estimate the content bounds independently on each selected page.

**Organize pages** can include several input PDFs. The sequence `1:3,1;2:1-2;1:2` starts with pages 3 and 1 of input 1, inserts pages 1 and 2 of input 2, and finishes with page 2 of input 1. The thumbnail editor generates this sequence when you drag, duplicate or remove pages. Undo and redo are available in that editor.

## Editing and redaction

An edit is an overlay placed in a separate output. Watermark opacity uses a fraction between 0 and 1. Page number labels accept `{n}` for the current label and `{total}` for the count of selected pages. In freehand mode enter normalized points such as `0.2,0.3;0.3,0.4;0.4,0.32`.

Use **Redact PDF** for permanent removal. Drag a region, enter one or more rectangles, or enter `emails` to detect email addresses on uncropped selectable text pages. Review the whole result before sharing. Redaction rebuilds every page from images and discards source text, links, attachments, forms, metadata and signatures. Cropping leaves the hidden area in the PDF.

Digital signing requires a PKCS#12 file and its password. A signature report gives separate results for cryptographic validity, byte integrity, and certificate trust. Supply a certificate you trust for chain evaluation. The verifier performs offline checks, so fresh online revocation and trusted timestamp verification remain outside this release.

An AES-256 document open password controls access. Printing and copying settings are enforced by supporting PDF viewers. Protect and unlock use new output files. Do not apply a normal editing operation to the only copy of a signed document.

## Workflows

**Run a workflow** accepts a preset, a saved JSON file, or custom steps. The first step receives all selected inputs. Each following step receives the previous step’s output. A ZIP contains the final output and a JSON report. File paths and passwords are supplied at runtime and omitted from saved step definitions.

```json
[
  {"tool": "merge"},
  {"tool": "numbers", "options": {"pattern": "Page {n} of {total}"}},
  {"tool": "watermark", "options": {"text": "REVIEW"}}
]
```

## Conversion expectations

Office layout depends on LibreOffice, fonts on the system, and document print settings. PDF-to-Word and editable slides reconstruct content heuristically. Image-based slides preserve the displayed page. Table extraction works best on digital PDFs with clear cell borders. Run OCR first when a scan has no text layer.

**Scans to PDF** imports image files and supports grayscale contrast cleanup and manual deskew. Capture images with your system scanner or camera app first. **Translate PDF** generates reflowed text with a compatible TrueType font. The visual layout and complex-script shaping depend on document and font support. Review generated translations and model answers against the original.

The app keeps recent outputs in memory for the current session. Use **Settings & history** to clear or turn off history or change the light and dark theme. Progress appears in the footer. Cancellation acts between processing steps. Some library calls finish their current operation before handing control back.
