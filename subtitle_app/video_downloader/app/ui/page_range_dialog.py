from __future__ import annotations

import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk

from app.core.bilibili_collection import expand_bilibili_page_range

_BG = "#12161c"
_PANEL = "#1a212b"
_TEXT = "#e8eef5"
_MUTED = "#8b9bb0"
_ACCENT = "#1e3a5f"
_ACCENT_HOVER = "#245080"


class PageRangeDialog(ctk.CTkToplevel):
    """输入同一视频的起止分 P 链接，补齐中间页码。"""

    def __init__(self, master) -> None:
        super().__init__(master)
        self.title("解析分P")
        self.geometry("680x360")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.configure(fg_color=_BG)
        self.urls: list[str] = []

        ctk.CTkLabel(
            self,
            text="补齐分P",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=_TEXT,
        ).pack(anchor="w", padx=18, pady=(16, 4))
        ctk.CTkLabel(
            self,
            text="填写同一个视频的起始和结束链接。程序会按 p 从小到大补齐中间每一集（含起止），再逐集解析。",
            text_color=_MUTED,
            wraplength=640,
            justify="left",
        ).pack(anchor="w", padx=18, pady=(0, 8))

        self.start_var = ctk.StringVar()
        self.end_var = ctk.StringVar()
        self._add_field("起始链接", self.start_var, "例如 …/BV…/?p=1")
        self._add_field("结束链接", self.end_var, "例如 …/BV…/?p=30")

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.pack(fill="x", padx=18, pady=(12, 16))
        ctk.CTkButton(
            actions,
            text="取消",
            width=90,
            fg_color="#2a3441",
            hover_color="#3a4656",
            command=self.destroy,
        ).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            actions,
            text="开始解析",
            width=110,
            fg_color=_ACCENT,
            hover_color=_ACCENT_HOVER,
            command=self._confirm,
        ).pack(side="right")

        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(50, self._focus_first)

    def _focus_first(self) -> None:
        inner = getattr(self._start_entry, "_entry", self._start_entry)
        inner.focus_set()

    def _add_field(self, label: str, variable: ctk.StringVar, placeholder: str) -> None:
        ctk.CTkLabel(self, text=label, anchor="w", text_color=_TEXT).pack(
            fill="x", padx=18, pady=(6, 2)
        )
        entry = ctk.CTkEntry(
            self,
            textvariable=variable,
            placeholder_text=placeholder,
            height=36,
            fg_color=_PANEL,
            border_color="#2a3544",
        )
        entry.pack(fill="x", padx=18)
        entry.bind("<Return>", lambda _e: self._confirm())
        self._attach_paste_menu(entry)
        if not hasattr(self, "_start_entry"):
            self._start_entry = entry

    def _attach_paste_menu(self, entry: ctk.CTkEntry) -> None:
        menu = tk.Menu(
            self,
            tearoff=0,
            bg="#1c2430",
            fg=_TEXT,
            activebackground=_ACCENT,
            activeforeground=_TEXT,
        )

        def paste() -> None:
            try:
                text = self.clipboard_get()
            except tk.TclError:
                return
            inner = getattr(entry, "_entry", entry)
            try:
                inner.delete("sel.first", "sel.last")
            except tk.TclError:
                pass
            inner.insert("insert", text)

        def select_all() -> None:
            inner = getattr(entry, "_entry", entry)
            inner.select_range(0, "end")
            inner.icursor("end")

        menu.add_command(label="粘贴", command=paste)
        menu.add_command(label="全选", command=select_all)

        def popup(event) -> None:
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        targets = [entry]
        inner = getattr(entry, "_entry", None)
        if inner is not None:
            targets.append(inner)
        for widget in targets:
            widget.bind("<Button-3>", popup)

    def _confirm(self) -> None:
        try:
            urls = expand_bilibili_page_range(self.start_var.get(), self.end_var.get())
        except ValueError as exc:
            messagebox.showinfo("无法补齐分P", str(exc), parent=self)
            return
        first = _page_of(urls[0])
        last = _page_of(urls[-1])
        if not messagebox.askyesno(
            "确认解析",
            f"将解析第 {first}–{last} 分P，共 {len(urls)} 集。\n\n是否继续？",
            parent=self,
        ):
            return
        self.urls = urls
        self.destroy()


def _page_of(url: str) -> int:
    query = url.split("p=", 1)[-1]
    return int(query) if query.isdigit() else 0
