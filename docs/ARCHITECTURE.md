# Architecture and threat model

## Components

```mermaid
flowchart LR
    GUI[CustomTkinter desktop] --> Registry[Tool catalog]
    CLI[Command line] --> Registry
    Registry --> Validate[Validate files and options]
    Validate --> Operation[Domain modules]
    Operation --> Libraries[PDF, rendering and Office libraries]
    Operation --> Optional[Optional local processes]
    Operation --> Stage[Stage and verify output]
    Stage --> Publish[Publish by atomic rename]
    Operation --> Events[Worker progress and results]
    Events --> GUI
```

| Module | Responsibility |
| --- | --- |
| `app.py`, `organizer_ui.py` | Windows, routing, worker events, settings and session history, file selection, and interactive previews |
| `cli.py`, `tools.py` | CLI parsing, shared tool metadata, typed options, validation, and workflow execution |
| `files.py`, `render.py` | Bounds and file validation, staged writes, cancellation, subprocess handling, and serialized PDFium rendering |
| `organize.py`, `optimize.py` | Page copying and transformations, compression, structural recovery, and cropping |
| `convert.py`, `external.py` | Image and Office conversions and local browser, OCR, and archival engines |
| `edit.py`, `security.py` | Overlays, comparison, forms, encryption, signature validation, and redaction |
| `extract.py`, `intelligence.py` | Structured extraction, Markdown, ranking, and loopback model integrations |

## Decisions

- Use pypdf for page objects and outlines so ordinary organization preserves selectable text, embedded media, and page geometry. Use PDFium when the output actually needs pixels or a preview. PDFium calls share a lock because its native API cannot be called concurrently from different threads. [PDFium threading model](https://pypdfium2.readthedocs.io/en/stable/python_api.html#incompatibility-with-threading)
- Keep GUI operations on the Tk main thread. A job worker sends progress and outcomes through a queue. A cancel event is checked at page and publication boundaries. The GUI supports one active document job per window.
- Stage outputs in their destination directory. Recheck file identity and run format-specific verification before renaming. A previously published output remains intact when the next operation fails or is cancelled.
- Rebuild redacted outputs from painted pixels. The new PDF contains fresh page and image objects. This trades text selection, forms, and vector quality for straightforward removal of underlying and embedded source content.
- Keep optional heavyweight programs and models separate. Core document processing is offline. A website print request uses an isolated browser context. The Ollama adapter uses a fixed IPv4 loopback address, no proxy, and no redirects.
- Use a local session history held in memory. The application has no database or telemetry dependency. The desktop app operates as the current Windows user.

## Threat model

| Input or threat | Control | Residual risk |
| --- | --- | --- |
| Output points to input, alias or hard link | Resolve paths, check file identity and block source collisions | Concurrent external renames remain possible in a directory controlled by another process |
| Invalid or hostile PDF | Header and dimensions checks, page and input size limits, current parsers and fixed processing limits | Parsing occurs in the app process for native PDF tools. A parser flaw or decompression bomb can still disrupt it |
| Sensitive temporary documents | Unique staging and temporary directories, no plaintext password persistence, cooperative cleanup | A crash or abrupt power loss can leave files on disk. Removal is ordinary filesystem deletion |
| Untrusted HTML | Local mode disables scripts and routes only an isolated synthetic document origin. Online mode requires explicit consent | The browser is a separate dependency. Online rendering can vary and the destination receives requests |
| Hostile attachment names or spreadsheet cells | Generated archive names, inert attachment extensions, and literal spreadsheet cell values | Exported files still contain document-supplied bytes and must be handled as untrusted |
| Document text contains model instructions | Pass excerpts as data, constrain retrieval, use a local model with no tools | Output may misread the text, invent a citation, or follow a misleading excerpt |
| Signed or encrypted output is misunderstood | Report trust and byte integrity separately and require the authorized password for unlocking | Offline trust needs an independently trusted certificate. PDF copy and print permissions depend on viewer enforcement |

## Performance boundaries

The range parser expands selected indexes in O(k) time and O(k) space, where k is the number of expanded indexes. Merge visits every selected page and writes cloned PDF objects. Actual CPU and memory scale with document streams, fonts, object duplication and parser behavior. JPEG export and redaction scale with rendered pixels. Increasing DPI scales pixel count quadratically. Each PDF input is capped at 1 GiB and 25,000 pages. A render is capped at 40 million pixels and a thumbnail organization session at 300 pages. The benchmark records Python allocation peaks, which exclude native allocations.
