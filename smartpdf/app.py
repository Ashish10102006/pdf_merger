"""Windows desktop interface for the shared SmartPDF tools."""

from __future__ import annotations

import json
import os
import tkinter as tk
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk
from PIL import ImageTk

from . import __version__
from .files import Cancelled, Context, ToolError
from .organizer_ui import PageOrganizer
from .render import renderer
from .tools import CATALOG, TOOLS, Option, Tool

ACCENT = ("#16634f", "#85d6b8")
ACCENT_TEXT = ("#ffffff", "#092d22")
MUTED = ("#546960", "#a5bdb2")
CARD = ("#ffffff", "#17221e")
SURFACE = ("#eef3ef", "#101916")
NAV = ("#e4eee7", "#15231d")

DESCRIPTIONS = {
    "Organize": "Merge, split and reorder pages.",
    "Optimize": "Compress, crop or repair files.",
    "Convert": "Work with images, tables and Office files.",
    "Edit": "Add annotations, page numbers and form fields.",
    "Security": "Protect, sign, verify or redact a document.",
    "Extract": "Recover text, images and document data.",
    "Intelligence": "Summarize, search or use a local model.",
    "Automate": "Reuse a sequence of PDF operations.",
}


def _font(size: int, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family="Segoe UI", size=size, weight=weight)


class Toolkit(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("Light")
        super().__init__(fg_color=SURFACE)
        self.title("SmartPDF Toolkit")
        self.geometry("1250x790")
        self.minsize(910, 620)
        icon = Path(__file__).resolve().parent.parent / "assets" / "smartpdf.ico"
        if icon.is_file() and os.name == "nt":
            self.iconbitmap(default=str(icon))
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        self.tool: Tool | None = None
        self.sources: list[Path] = []
        self.controls = {}
        self.job: Context | None = None
        self.events = Queue()
        self.pending_close = False
        self.preview_id = 0
        self.preview_index = 0
        self.preview_count = 0
        self.preview_scale = 1.0
        self.preview_photo = None
        self.preview_drag = None
        self.preview_mark = None
        self.dragged_source = None
        self.history: list[tuple[str, Path]] = []
        self.keep_history = tk.BooleanVar(self, True)
        self.status = tk.StringVar(self, "Ready")
        self.protocol("WM_DELETE_WINDOW", self.close)

        sidebar = ctk.CTkFrame(self, fg_color=NAV, corner_radius=0, width=235)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(3, weight=1)
        ctk.CTkLabel(sidebar, text="SmartPDF", font=_font(26, "bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=19, pady=(19, 7)
        )
        ctk.CTkButton(
            sidebar,
            text="All tools",
            anchor="w",
            command=self.home,
            fg_color=ACCENT,
            text_color=ACCENT_TEXT,
            font=_font(14, "bold"),
        ).grid(row=1, column=0, padx=16, pady=5, sticky="ew")
        self.query = tk.StringVar(self)
        self.query.trace_add("write", lambda *_: self.filter_tools())
        search = ctk.CTkEntry(sidebar, textvariable=self.query, placeholder_text="Find a tool")
        search.grid(row=2, column=0, sticky="ew", padx=16, pady=(6, 2))
        self.bind("<Control-f>", lambda _event: (search.focus_set(), search.select_range(0, "end")))
        self.nav = ctk.CTkScrollableFrame(sidebar, fg_color="transparent", width=206, corner_radius=0)
        self.nav.grid(row=3, column=0, sticky="nsew", padx=(10, 5), pady=(4, 2))
        ctk.CTkButton(
            sidebar,
            text="Settings & history",
            command=self.settings,
            anchor="w",
            fg_color="transparent",
            text_color=ACCENT,
            hover_color=("#d4e7db", "#233a2d"),
        ).grid(row=4, column=0, padx=16, pady=8, sticky="ew")

        self.workspace = ctk.CTkFrame(self, fg_color="transparent")
        self.workspace.grid(row=0, column=1, sticky="nsew", padx=24, pady=(19, 15))
        self.workspace.columnconfigure(0, weight=1)
        self.workspace.rowconfigure(1, weight=1)
        self.title_area = ctk.CTkFrame(self.workspace, fg_color="transparent")
        self.title_area.grid(row=0, column=0, sticky="ew", pady=(0, 13))
        self.heading = ctk.CTkLabel(self.title_area, text="", font=_font(32, "bold"), anchor="w")
        self.heading.pack(fill="x")
        self.subtitle = ctk.CTkLabel(self.title_area, text="", anchor="w", font=_font(14), text_color=MUTED)
        self.subtitle.pack(fill="x", pady=(1, 0))
        self.body = ctk.CTkFrame(self.workspace, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew")
        self.footer = ctk.CTkFrame(self.workspace, fg_color=CARD, corner_radius=10)
        self.footer.grid(row=2, column=0, sticky="ew", pady=(13, 0))
        self.footer.columnconfigure(0, weight=1)
        ctk.CTkLabel(self.footer, textvariable=self.status, anchor="w", font=_font(13), text_color=MUTED).grid(
            row=0, column=0, sticky="ew", padx=12, pady=8
        )
        self.progress = ctk.CTkProgressBar(self.footer, height=7, width=140, progress_color=ACCENT)
        self.progress.grid(row=0, column=1, sticky="e", padx=8)
        self.progress.set(0)
        self.cancel = ctk.CTkButton(
            self.footer,
            text="Cancel",
            width=75,
            height=28,
            command=self.cancel_job,
            state="disabled",
            fg_color=ACCENT,
            text_color=ACCENT_TEXT,
        )
        self.cancel.grid(row=0, column=2, padx=(3, 12), pady=8)
        self._theme_tables()
        self.filter_tools()
        self.home()
        self.after(45, self._poll)
        self.bind("<Control-o>", lambda _: self.add_inputs() if self.tool and self.tool.maximum else None)
        self.bind("<Control-Return>", lambda _: self.start_job() if self.tool else None)

    def _theme_tables(self):
        dark = ctk.get_appearance_mode() == "Dark"
        style = ttk.Style(self)
        style.theme_use("clam")
        for name in ("Input.Treeview", "PageOrder.Treeview"):
            style.configure(
                name,
                font=("Segoe UI", 10),
                rowheight=90 if name.startswith("PageOrder") else 27,
                background="#17221e" if dark else "#ffffff",
                fieldbackground="#17221e" if dark else "#ffffff",
                foreground="#e5f0e9" if dark else "#18352b",
                borderwidth=0,
            )
            style.map(
                name,
                background=[("selected", "#245441" if dark else "#cde9d9")],
                foreground=[("selected", "#ffffff" if dark else "#18352b")],
            )

    def filter_tools(self, category: str | None = None):
        for item in self.nav.winfo_children():
            item.destroy()
        query = self.query.get().strip().casefold()
        for group in DESCRIPTIONS:
            if category is not None and group != category:
                continue
            tools = [
                item
                for item in TOOLS
                if item.category == group
                and (not query or query in f"{item.title} {item.description} {item.category}".casefold())
            ]
            if not tools:
                continue
            ctk.CTkLabel(self.nav, text=group, font=_font(12, "bold"), text_color=MUTED, anchor="w").pack(
                fill="x", padx=7, pady=(9, 0)
            )
            for item in tools:
                ctk.CTkButton(
                    self.nav,
                    text=item.title,
                    anchor="w",
                    height=29,
                    fg_color="transparent",
                    hover_color=("#d1e5d8", "#284438"),
                    text_color=("#1c352b", "#e0f0e6"),
                    font=_font(13),
                    command=lambda selected=item: self.select_tool(selected),
                ).pack(fill="x", pady=1)

    def _replace_body(self, title: str, subtitle: str):
        self.preview_id += 1
        self.preview_photo = None
        self.heading.configure(text=title)
        self.subtitle.configure(text=subtitle)
        for child in self.body.winfo_children():
            child.destroy()
        self.body.rowconfigure(0, weight=1)
        self.body.columnconfigure(0, weight=1)
        self.body.columnconfigure(1, weight=0, minsize=0)

    def home(self):
        self.tool = None
        self.filter_tools()
        self._replace_body("PDF tools", "Choose a tool to work with your documents.")
        cards = ctk.CTkScrollableFrame(self.body, fg_color="transparent", corner_radius=0)
        cards.grid(row=0, column=0, sticky="nsew")
        cards.columnconfigure((0, 1), weight=1, uniform="cards")
        for index, (category, description) in enumerate(DESCRIPTIONS.items()):
            card = ctk.CTkFrame(cards, fg_color=CARD, corner_radius=13)
            card.grid(row=index // 2, column=index % 2, padx=(0, 12), pady=(0, 12), sticky="ew")
            ctk.CTkLabel(card, text=category, font=_font(20, "bold"), anchor="w").pack(
                fill="x", padx=17, pady=(13, 0)
            )
            ctk.CTkLabel(card, text=description, text_color=MUTED, anchor="w", font=_font(13)).pack(
                fill="x", padx=17
            )
            ctk.CTkButton(
                card,
                text=f"Browse {category.lower()} tools",
                command=lambda group=category: self.browse(group),
                fg_color="transparent",
                text_color=ACCENT,
                hover_color=("#e4f0e9", "#233a2d"),
                anchor="w",
                width=148,
                font=_font(13, "bold"),
            ).pack(anchor="w", padx=12, pady=(4, 10))

    def browse(self, group: str):
        self.query.set("")
        self.filter_tools(group)
        self.select_tool(next(tool for tool in TOOLS if tool.category == group))

    def select_tool(self, tool: Tool):
        previous_sources = self.sources
        self.sources = [
            path for path in previous_sources if not tool.accepts or path.suffix.lower() in tool.accepts
        ][: tool.maximum]
        self._replace_body(tool.title, tool.description)
        self.tool = tool
        self.controls = {}
        form = ctk.CTkScrollableFrame(self.body, fg_color=CARD, corner_radius=12)
        form.grid(row=0, column=0, sticky="nsew")
        form.columnconfigure(0, weight=1)
        row = 0
        if tool.maximum:
            row = self._input_panel(form)
        for option in tool.options:
            row = self._option(form, row, option)
        self.run = ctk.CTkButton(
            form,
            text=f"Save {tool.suffix.upper()[1:]}",
            command=self.start_job,
            fg_color=ACCENT,
            text_color=ACCENT_TEXT,
            font=_font(14, "bold"),
            height=38,
            state="disabled" if self.job else "normal",
        )
        self.run.grid(row=row, column=0, padx=16, pady=(16, 18), sticky="w")
        if ".pdf" in tool.accepts and tool.maximum:
            self._preview_panel()
            self.preview_index = 0
            self.request_preview()

    def _input_panel(self, form):
        ctk.CTkLabel(form, text="Input files", font=_font(16, "bold"), anchor="w").grid(
            row=0, column=0, sticky="ew", padx=16, pady=(13, 4)
        )
        self.inputs = ttk.Treeview(form, show="tree", style="Input.Treeview", height=4, selectmode="browse")
        self.inputs.column("#0", width=300, stretch=True)
        self.inputs.grid(row=1, column=0, sticky="ew", padx=16, pady=4)
        self.inputs.bind("<<TreeviewSelect>>", self._select_preview)
        self.inputs.bind(
            "<ButtonPress-1>", lambda event: setattr(self, "dragged_source", self.inputs.identify_row(event.y))
        )
        self.inputs.bind("<B1-Motion>", self._drag_input)
        self.inputs.bind("<ButtonRelease-1>", self._finish_input_drag)
        self.inputs.bind("<Delete>", lambda _: self.remove_input())
        self._draw_inputs()
        actions = ctk.CTkFrame(form, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew", padx=12, pady=(2, 6))
        for label, command in (
            ("Add files", self.add_inputs),
            ("Remove", self.remove_input),
            ("Clear", self.clear_inputs),
        ):
            ctk.CTkButton(
                actions,
                text=label,
                width=84,
                height=29,
                command=command,
                fg_color=("#dfede4", "#294236"),
                text_color=("#174332", "#d7f0e1"),
            ).pack(side="left", padx=4)
        row = 3
        if self.tool.key == "organize":
            ctk.CTkButton(
                form, text="Arrange page thumbnails", command=self.arrange, fg_color=ACCENT, text_color=ACCENT_TEXT
            ).grid(row=row, column=0, sticky="w", padx=16, pady=5)
            row += 1
        return row

    def _option(self, form, row: int, option: Option) -> int:
        column = ctk.CTkFrame(form, fg_color="transparent")
        column.grid(row=row, column=0, sticky="ew", padx=16, pady=(6, 3))
        column.columnconfigure(0, weight=1)
        variable = tk.StringVar(self, option.default)
        if option.kind == "boolean":
            control = ctk.CTkCheckBox(
                column,
                text=option.label,
                variable=variable,
                onvalue="true",
                offvalue="false",
                fg_color=ACCENT,
                hover_color=ACCENT,
            )
            control.grid(row=0, column=0, sticky="w", pady=3)
        else:
            ctk.CTkLabel(column, text=option.label, font=_font(13, "bold"), anchor="w").grid(
                row=0, column=0, sticky="ew"
            )
            if option.choices:
                control = ctk.CTkOptionMenu(
                    column,
                    variable=variable,
                    values=list(option.choices),
                    fg_color=ACCENT,
                    text_color=ACCENT_TEXT,
                    button_color=("#0c4c3a", "#68bd9d"),
                )
            elif option.kind == "multiline":
                control = ctk.CTkTextbox(column, height=78, border_width=1)
                control.insert("1.0", option.default)
            else:
                control = ctk.CTkEntry(column, textvariable=variable, show="•" if option.kind == "secret" else "")
            control.grid(row=1, column=0, sticky="ew")
            if option.kind == "path":
                ctk.CTkButton(
                    column,
                    text="Browse",
                    width=75,
                    command=lambda: self._browse_option(variable),
                    fg_color=ACCENT,
                    text_color=ACCENT_TEXT,
                ).grid(row=1, column=1, padx=(6, 0))
        if option.help:
            ctk.CTkLabel(column, text=option.help, font=_font(11), anchor="w", text_color=MUTED).grid(
                row=2, column=0, sticky="ew"
            )
        self.controls[option.name] = control if option.kind == "multiline" else variable
        return row + 1

    def _browse_option(self, variable):
        if value := filedialog.askopenfilename(parent=self):
            variable.set(value)

    def _draw_inputs(self):
        for item in self.inputs.get_children():
            self.inputs.delete(item)
        for index, path in enumerate(self.sources):
            self.inputs.insert("", "end", iid=str(index), text=path.name)

    def add_inputs(self):
        if not self.tool or self.job:
            return
        filetypes = (
            [("Supported documents", " ".join(f"*{suffix}" for suffix in self.tool.accepts))]
            if self.tool.accepts
            else []
        )
        filetypes.append(("All files", "*.*"))
        if self.tool.maximum == 1:
            result = filedialog.askopenfilename(parent=self, filetypes=filetypes)
            if result:
                self.sources = [Path(result)]
        else:
            result = filedialog.askopenfilenames(parent=self, filetypes=filetypes)
            for path in map(Path, result):
                if len(self.sources) >= self.tool.maximum:
                    break
                if path not in self.sources:
                    self.sources.append(path)
        self._draw_inputs()
        self.preview_index = 0
        self.request_preview()

    def remove_input(self):
        if self.job:
            return
        if selected := self.inputs.selection():
            self.sources.pop(int(selected[0]))
            self._draw_inputs()
            self.preview_index = 0
            self.request_preview()

    def clear_inputs(self):
        if not self.job:
            self.sources.clear()
            self._draw_inputs()
            self.preview_index = 0
            self.request_preview()

    def _drag_input(self, event):
        over = self.inputs.identify_row(event.y)
        if not self.job and self.dragged_source and over and self.dragged_source != over:
            self.inputs.move(self.dragged_source, "", self.inputs.index(over))

    def _finish_input_drag(self, _event):
        self.dragged_source = None
        current = list(map(int, self.inputs.get_children()))
        if current != list(range(len(self.sources))):
            self.sources = [self.sources[index] for index in current]
            self._draw_inputs()
            self.preview_index = 0
            self.request_preview()

    def arrange(self):
        if self.job or not self.sources:
            return
        order = self.controls["order"]
        PageOrganizer(self, self.sources.copy(), order.set)

    def _preview_panel(self):
        self.body.columnconfigure(1, weight=1, minsize=270)
        pane = ctk.CTkFrame(self.body, fg_color=CARD, corner_radius=12)
        pane.grid(row=0, column=1, sticky="nsew", padx=(14, 0))
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(1, weight=1)
        self.preview_label = ctk.CTkLabel(pane, text="Page preview", anchor="w", font=_font(16, "bold"))
        self.preview_label.grid(row=0, column=0, sticky="ew", padx=13, pady=(13, 5))
        viewport = ctk.CTkFrame(pane, fg_color="transparent")
        viewport.grid(row=1, column=0, sticky="nsew", padx=10, pady=4)
        viewport.rowconfigure(0, weight=1)
        viewport.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(viewport, background="#dbe7df", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(viewport, orient="vertical", command=self.canvas.yview)
        horizontal = ttk.Scrollbar(viewport, orient="horizontal", command=self.canvas.xview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.canvas.bind("<Button-1>", self._start_region)
        self.canvas.bind("<B1-Motion>", self._draw_region)
        self.canvas.bind("<ButtonRelease-1>", self._set_region)
        controls = ctk.CTkFrame(pane, fg_color="transparent")
        controls.grid(row=2, column=0, sticky="ew", padx=10, pady=(1, 10))
        for label, command in (
            ("Prev", lambda: self.move_preview(-1)),
            ("Next", lambda: self.move_preview(1)),
            ("−", lambda: self.zoom(0.8)),
            ("+", lambda: self.zoom(1.25)),
        ):
            ctk.CTkButton(
                controls, text=label, width=46, height=28, command=command, fg_color=ACCENT, text_color=ACCENT_TEXT
            ).pack(side="left", padx=2)

    def _select_preview(self, _event):
        self.preview_index = 0
        self.request_preview()

    def request_preview(self):
        if not self.tool or ".pdf" not in self.tool.accepts:
            return
        self.preview_id += 1
        self.preview_photo = None
        self.preview_drag = None
        self.canvas.delete("all")
        selected = self.inputs.selection()
        path = self.sources[int(selected[0])] if selected else next(iter(self.sources), None)
        if not path or path.suffix.lower() != ".pdf":
            self.preview_label.configure(text="Page preview")
            self.preview_count = 0
            return
        edge = round(max(235, min(540, self.canvas.winfo_width() - 12)) * self.preview_scale)
        self.preview_label.configure(text="Rendering preview…")
        Thread(target=self._render, args=(self.preview_id, path, self.preview_index, edge), daemon=True).start()

    def _render(self, request_id, path, index, edge):
        try:
            with renderer(path) as pdf:
                data = (request_id, index, pdf.count, pdf.page(index, max_edge=edge, dpi=180))
            self.events.put(("preview", data))
        except Exception:
            self.events.put(("preview", (request_id, index, 0, None)))

    def _show_preview(self, data):
        request_id, index, count, image = data
        if request_id != self.preview_id or not self.tool or ".pdf" not in self.tool.accepts:
            if image:
                image.close()
            return
        self.preview_count = count
        if image is None:
            self.preview_label.configure(text="Preview unavailable")
            return
        self.preview_label.configure(text=f"Page {index + 1} / {count}")
        self.preview_photo = ImageTk.PhotoImage(image, master=self)
        self.preview_size = image.size
        image.close()
        self.canvas.create_image(6, 6, image=self.preview_photo, anchor="nw")
        self.canvas.configure(scrollregion=(0, 0, self.preview_size[0] + 12, self.preview_size[1] + 12))

    def move_preview(self, step):
        if 0 <= self.preview_index + step < self.preview_count:
            self.preview_index += step
            self.request_preview()

    def zoom(self, scale):
        self.preview_scale = min(2.4, max(0.55, self.preview_scale * scale))
        self.request_preview()

    def _point(self, event):
        width, height = self.preview_size
        return (
            max(6, min(width + 6, self.canvas.canvasx(event.x))),
            max(6, min(height + 6, self.canvas.canvasy(event.y))),
        )

    def _start_region(self, event):
        if self.preview_photo and "area" in self.controls:
            self.preview_drag = self._point(event)
            if self.preview_mark:
                self.canvas.delete(self.preview_mark)
            self.preview_mark = self.canvas.create_rectangle(
                *self.preview_drag, *self.preview_drag, outline="#0d9070", width=2, dash=(4, 2)
            )

    def _draw_region(self, event):
        if self.preview_drag is not None:
            self.canvas.coords(self.preview_mark, *self.preview_drag, *self._point(event))

    def _set_region(self, event):
        if self.preview_drag is None:
            return
        x, y = self._point(event)
        x0, x1 = sorted((x, self.preview_drag[0]))
        y0, y1 = sorted((y, self.preview_drag[1]))
        self.preview_drag = None
        if x1 - x0 > 3 and y1 - y0 > 3:
            width, height = self.preview_size
            self.controls["area"].set(
                ",".join(
                    f"{value:.6f}"
                    for value in ((x0 - 6) / width, (y0 - 6) / height, (x1 - 6) / width, (y1 - 6) / height)
                )
            )

    def start_job(self):
        tool = self.tool
        if self.job or tool is None:
            return
        if not tool.minimum <= len(self.sources) <= tool.maximum:
            self.status.set(f"Choose {tool.minimum}–{tool.maximum} input files.")
            return
        values = {
            option.name: (
                self.controls[option.name].get("1.0", "end-1c")
                if option.kind == "multiline"
                else self.controls[option.name].get()
            )
            for option in tool.options
        }
        source = next(iter(self.sources), None)
        name = (source.stem + "-" if source else "") + tool.key + tool.suffix
        result = filedialog.asksaveasfilename(
            parent=self,
            initialfile=name,
            defaultextension=tool.suffix,
            filetypes=[(tool.suffix[1:].upper() + " files", "*" + tool.suffix)],
        )
        if not result:
            return
        target = Path(result)
        ctx = Context(progress=lambda done, total, label: self.events.put(("progress", (done, total, label))))
        self.job = ctx
        self.run.configure(state="disabled")
        self.cancel.configure(state="normal")
        self.progress.set(0)
        self.status.set("Starting…")
        files = self.sources.copy()
        Thread(target=self._worker, args=(tool, files, target, values, ctx), daemon=True).start()

    def _worker(self, tool, files, target, values, ctx):
        try:
            result = tool.run(files, target, values, ctx)
            self.events.put(("complete", (tool.title, target, result)))
        except Cancelled:
            self.events.put(("cancelled", None))
        except ToolError as exc:
            self.events.put(("error", str(exc)))
        except PermissionError:
            self.events.put(("error", "The file or folder is locked or you do not have permission to use it."))
        except MemoryError:
            self.events.put(
                ("error", "There is not enough memory for this job. Try fewer pages or a lower resolution.")
            )
        except Exception as exc:
            self.events.put(
                ("error", f"Could not complete this job ({type(exc).__name__}). Check the inputs and options.")
            )
        finally:
            values.clear()

    def _poll(self):
        try:
            while True:
                event, data = self.events.get_nowait()
                if event == "preview":
                    self._show_preview(data)
                elif event == "progress":
                    done, total, label = data
                    self.progress.set(done / max(1, total))
                    self.status.set(label)
                else:
                    self._finish_job(event, data)
                    if self.pending_close:
                        self.destroy()
                        return
        except Empty:
            self.after(45, self._poll)

    def _finish_job(self, event, data):
        self.job = None
        self.cancel.configure(state="disabled")
        if self.tool:
            self.run.configure(state="normal")
            for option in self.tool.options:
                if option.kind == "secret":
                    self.controls[option.name].set("")
        if event == "complete":
            title, output, result = data
            self.status.set(f"Saved {output.name}")
            self.progress.set(1)
            if self.keep_history.get():
                self.history.append((title, output))
                self.history[:] = self.history[-30:]
            if isinstance(result, dict) and "reduction_percent" in result:
                messagebox.showinfo(
                    title,
                    f"Original {result['original_bytes']:,} bytes\n"
                    f"Output {result['output_bytes']:,} bytes\n"
                    f"Reduction {result['reduction_percent']:.2f}%",
                    parent=self,
                )
        else:
            self.progress.set(0)
            self.status.set("Cancelled" if event == "cancelled" else "Operation failed")
            if event == "error" and not self.pending_close:
                messagebox.showerror("SmartPDF Toolkit", data, parent=self)

    def cancel_job(self):
        if self.job:
            self.job.cancelled.set()
            self.status.set("Cancelling…")

    def close(self):
        if self.job:
            self.pending_close = True
            self.cancel_job()
        else:
            self.destroy()

    def settings(self):
        self.tool = None
        self._replace_body("Settings & history", f"SmartPDF Toolkit {__version__}")
        pane = ctk.CTkScrollableFrame(self.body, fg_color=CARD, corner_radius=12)
        pane.grid(row=0, column=0, sticky="nsew")
        ctk.CTkLabel(pane, text="Appearance", font=_font(16, "bold"), anchor="w").pack(
            fill="x", padx=16, pady=(12, 3)
        )
        ctk.CTkOptionMenu(
            pane,
            values=["Light", "Dark", "System"],
            command=self.change_theme,
            fg_color=ACCENT,
            text_color=ACCENT_TEXT,
        ).pack(anchor="w", padx=16, pady=4)
        ctk.CTkCheckBox(
            pane,
            text="Keep completed jobs in this session's history",
            variable=self.keep_history,
            command=self._clear_if_disabled,
            fg_color=ACCENT,
        ).pack(anchor="w", padx=16, pady=(18, 5))
        ctk.CTkButton(
            pane, text="Clear history", fg_color=ACCENT, text_color=ACCENT_TEXT, command=self.clear_history
        ).pack(anchor="w", padx=16, pady=4)
        for title, path in reversed(self.history):
            ctk.CTkButton(
                pane,
                fg_color="transparent",
                text_color=ACCENT,
                hover_color=("#e4f0e9", "#233a2d"),
                anchor="w",
                text=f"{path.name} · {title}",
                command=lambda file=path: self._open(file),
            ).pack(fill="x", padx=12, pady=2)

    def clear_history(self):
        self.history.clear()
        self.settings()

    def _clear_if_disabled(self):
        if not self.keep_history.get():
            self.clear_history()

    def change_theme(self, theme):
        ctk.set_appearance_mode(theme)
        self._theme_tables()

    def _open(self, path):
        try:
            if os.name == "nt":
                os.startfile(path)
        except OSError:
            self.status.set("The output file is unavailable.")


def launch(*, smoke_report: Path | None = None):
    app = Toolkit()
    if smoke_report is not None:

        def smoke():
            from tempfile import TemporaryDirectory

            from pypdf import PdfWriter

            from .files import read_pdf

            with TemporaryDirectory(prefix="smartpdf-smoke-") as directory:
                source = Path(directory) / "sample.pdf"
                target = Path(directory) / "merged.pdf"
                writer = PdfWriter()
                writer.add_blank_page(300, 360)
                writer.write(source)
                CATALOG["merge"].run([source, source], target, {}, Context())
                pages = len(read_pdf(target).pages)
                with renderer(target) as pdf:
                    with pdf.page(0, max_edge=100) as image:
                        size = image.size
            for tool in TOOLS:
                app.select_tool(tool)
            app.home()
            app.update_idletasks()
            smoke_report.write_text(
                json.dumps(
                    {"title": app.title(), "tools": len(TOOLS), "merged_pages": pages, "rendered_size": size}
                ),
                encoding="utf-8",
            )
            app.quit()

        def run_smoke():
            try:
                smoke()
            except Exception as exc:
                import traceback

                smoke_report.write_text(
                    json.dumps({"error": str(exc), "traceback": traceback.format_exc()}), encoding="utf-8"
                )
                app.quit()

        app.update()
        app.after(150, run_smoke)
    app.mainloop()
    if smoke_report is not None:
        app.destroy()
