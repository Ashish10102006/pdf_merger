"""Interactive thumbnail ordering with reversible edits."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from tkinter import ttk

import customtkinter as ctk
from PIL import ImageTk

from .files import ToolError
from .render import renderer


class PageOrganizer(ctk.CTkToplevel):
    def __init__(self, parent, paths: list[Path], on_apply: Callable[[str], None]):
        super().__init__(parent)
        self.title("Arrange pages • SmartPDF Toolkit")
        self.geometry("630x570")
        self.minsize(460, 360)
        self.transient(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.on_apply = on_apply
        self.cancelled = Event()
        self.inbox = Queue()
        self.undo: list[list[tuple]] = []
        self.redo: list[list[tuple]] = []
        self.order: list[tuple] = []
        self.original: list[tuple] = []
        self.images = {}
        self.drag = None
        self.drag_order = None
        self.protocol("WM_DELETE_WINDOW", self.close)

        self.status = ctk.CTkLabel(self, text="Rendering page thumbnails…", anchor="w")
        self.status.grid(row=0, column=0, sticky="ew", padx=18, pady=(12, 6))
        sheet = ctk.CTkFrame(self, fg_color="transparent")
        sheet.grid(row=1, column=0, sticky="nsew", padx=18)
        style = ttk.Style(self)
        style.configure("PageOrder.Treeview", rowheight=90)
        self.rows = ttk.Treeview(sheet, show="tree", style="PageOrder.Treeview", selectmode="browse")
        self.rows.column("#0", width=460, stretch=True)
        bar = ttk.Scrollbar(sheet, orient="vertical", command=self.rows.yview)
        self.rows.configure(yscrollcommand=bar.set)
        self.rows.pack(side="left", expand=True, fill="both")
        bar.pack(side="right", fill="y")
        self.rows.bind("<ButtonPress-1>", self._start_drag)
        self.rows.bind("<B1-Motion>", self._drag)
        self.rows.bind("<ButtonRelease-1>", self._finish_drag)

        controls = ctk.CTkFrame(self, fg_color="transparent")
        controls.grid(row=2, column=0, sticky="ew", padx=18, pady=9)
        for label, command in (
            ("Duplicate", self.duplicate),
            ("Remove", self.remove),
            ("Reverse", self.reverse),
            ("Reset", self.reset),
            ("Undo", self.go_back),
            ("Redo", self.go_forward),
        ):
            ctk.CTkButton(controls, text=label, width=76, height=30, command=command).pack(
                side="left", padx=(0, 5)
            )
        self.apply = ctk.CTkButton(self, text="Use this order", command=self.commit, state="disabled")
        self.apply.grid(row=3, column=0, sticky="e", padx=18, pady=(0, 14))
        Thread(target=self._load, args=(paths,), daemon=True).start()
        self.after(35, self._poll)

    def _load(self, paths):
        try:
            thumbnails = []
            for source, path in enumerate(paths, 1):
                with renderer(path) as document:
                    if len(thumbnails) + document.count > 300:
                        raise ToolError(
                            "The thumbnail editor supports 300 pages. Use the page order field for larger jobs."
                        )
                    for index in range(document.count):
                        if self.cancelled.is_set():
                            return
                        image = document.page(index, max_edge=72)
                        thumbnails.append((source, index + 1, path.name, image))
            self.inbox.put(("ready", thumbnails))
        except Exception as exc:
            self.inbox.put(("error", str(exc)))

    def _poll(self):
        try:
            state, data = self.inbox.get_nowait()
        except Empty:
            self.after(35, self._poll)
            return
        if state == "error":
            self.status.configure(text=data)
            return
        for source, page, name, image in data:
            self.images[source, page] = ImageTk.PhotoImage(image, master=self)
            image.close()
            self.original.append((source, page, name))
        self.order = self.original.copy()
        self.refresh()

    def refresh(self):
        self.rows.delete(*self.rows.get_children())
        for index, (source, page, name) in enumerate(self.order):
            self.rows.insert(
                "", "end", iid=str(index), text=f"  {name}   •   Page {page}", image=self.images[source, page]
            )
        self.status.configure(text=f"{len(self.order)} pages. Drag a row to move it.")
        self.apply.configure(state="normal" if self.order else "disabled")

    def _start_drag(self, event):
        self.drag = self.rows.identify_row(event.y)
        self.drag_order = self.order.copy()

    def _drag(self, event):
        over = self.rows.identify_row(event.y)
        if self.drag and over and self.drag != over:
            self.rows.move(self.drag, "", self.rows.index(over))

    def _finish_drag(self, _event):
        if self.drag_order is not None:
            order = [self.drag_order[int(item)] for item in self.rows.get_children()]
            self.change(order)
        self.drag_order = None
        self.drag = None

    def change(self, new):
        if new != self.order:
            self.undo.append(self.order)
            self.redo.clear()
            self.order = new
            self.refresh()

    def duplicate(self):
        if marked := self.rows.selection():
            index = int(marked[0])
            self.change(self.order[:index] + [self.order[index]] + self.order[index:])

    def remove(self):
        if (marked := self.rows.selection()) and len(self.order) > 1:
            index = int(marked[0])
            self.change(self.order[:index] + self.order[index + 1 :])

    def reverse(self):
        self.change(list(reversed(self.order)))

    def reset(self):
        self.change(self.original.copy())

    def go_back(self):
        if self.undo:
            self.redo.append(self.order)
            self.order = self.undo.pop()
            self.refresh()

    def go_forward(self):
        if self.redo:
            self.undo.append(self.order)
            self.order = self.redo.pop()
            self.refresh()

    def commit(self):
        if self.order:
            self.on_apply(";".join(f"{source}:{page}" for source, page, _ in self.order))
            self.close()

    def close(self):
        self.cancelled.set()
        self.destroy()
