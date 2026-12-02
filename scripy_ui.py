"""Scripy's neon desktop interface. Scraping remains in scripy_core."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
import json
import math
import os
from pathlib import Path
import queue
import random
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageFilter, ImageOps, ImageTk

from scripy_core import MODES, ScrapeConfig, ScrapeError, Scraper, export_records

BG = "#100910"
PANEL = "#180f1c"
FIELD = "#241529"
PINK = "#ff80bd"
PALE = "#ffc4df"
WHITE = "#fff0f8"
MUTED = "#ba9aaf"
LINE = "#563047"
MONO = "Consolas"
ASSETS = Path(__file__).resolve().parent / "assets"


class ScripyApp(tk.Tk):
    def __init__(self):
        self._load_private_fonts()
        super().__init__()
        self.title("Scripy 4.2 • Neon Studio")
        width = min(1240, self.winfo_screenwidth() - 60)
        height = min(850, self.winfo_screenheight() - 90)
        self.geometry(f"{width}x{height}")
        self.minsize(min(980, width), min(660, height))
        self.configure(background=BG)
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self.worker = None
        self.records = []
        self.visible_rows = []
        self.closing = False
        self.last_export = None
        self.current_screen = "landing"
        self._resize_jobs = {}
        self._backdrop_image = None
        self._workspace_size = None
        with Image.open(ASSETS / "spider-background.jpg") as image:
            self._art = ImageOps.exif_transpose(image).convert("RGB")
        with Image.open(ASSETS / "scripy-wordmark.png") as image:
            self._wordmark = image.convert("RGBA")
            # Ignore isolated grain in the transparent margin when fitting the title.
            mask = self._wordmark.getchannel("A").point(lambda value: 255 if value > 160 else 0)
            bounds = mask.filter(ImageFilter.MedianFilter(5)).getbbox()
            if bounds:
                left, top, right, bottom = bounds
                self._wordmark = self._wordmark.crop((max(0, left-8), max(0, top-8), min(image.width, right+8), min(image.height, bottom+8)))
        self._icon_photo = tk.PhotoImage(file=str(ASSETS / "scripy-icon.png"))
        self.iconphoto(True, self._icon_photo)
        self._theme()
        self._build_workspace()
        self._build_landing()
        self._show_landing()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Return>", self._landing_enter, add="+")
        self.bind("<Control-l>", lambda _: self._focus_source())
        self.bind("<Alt-Home>", lambda _: self._show_landing())
        self.after(80, self._drain_events)
        self.after(150, self._dark_titlebar)
        self._log("Ready. Choose a source or try the demo. Maximum data combines data types and explores linked pages.")

    @staticmethod
    def _load_private_fonts():
        """Make bundled faces available to this process without installing OS fonts."""
        if sys.platform == "win32":
            import ctypes
            load_font = ctypes.windll.gdi32.AddFontResourceExW
            load_font.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_void_p]
            load_font.restype = ctypes.c_int
            for path in (ASSETS / "fonts").glob("*.ttf"):
                load_font(str(path), 0x10, None)

    def _theme(self):
        from tkinter import font as tkfont
        families = set(tkfont.families(self))
        self.pixel_font = "Press Start 2P" if "Press Start 2P" in families else MONO
        self.display_font = "Audiowide" if "Audiowide" in families else "Segoe UI"
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background=PANEL, foreground=WHITE)
        style.configure("TFrame", background=PANEL)
        style.configure("TLabel", background=PANEL, foreground=WHITE)
        style.configure("Muted.TLabel", foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Eyebrow.TLabel", foreground=PINK, font=(self.pixel_font, 6))
        style.configure("TButton", background=FIELD, foreground=PALE, bordercolor=LINE,
                        lightcolor=LINE, darkcolor=LINE, borderwidth=1, padding=(12, 8),
                        font=("Segoe UI", 9, "bold"), focusthickness=1, focuscolor=PINK)
        style.map("TButton", background=[("disabled", "#211823"), ("active", "#482339")],
                  foreground=[("disabled", "#826677"), ("active", WHITE)],
                  bordercolor=[("focus", PINK), ("active", PINK)])
        style.configure("Primary.TButton", background=PINK, foreground="#250e20", bordercolor=PINK,
                        lightcolor=PINK, darkcolor=PINK)
        style.map("Primary.TButton", background=[("disabled", "#684255"), ("active", "#ffb5d9")],
                  foreground=[("disabled", "#c7a3b6"), ("active", "#250e20")])
        style.configure("Landing.TButton", font=(self.pixel_font, 7))
        style.configure("Landing.Primary.TButton", font=(self.pixel_font, 7))
        style.configure("Small.TButton", padding=(9, 5), font=("Segoe UI", 9))
        style.configure("TEntry", fieldbackground=FIELD, foreground=WHITE, bordercolor=LINE,
                        lightcolor=LINE, darkcolor=LINE, insertcolor=PINK, padding=(9, 7),
                        selectbackground="#a53873", selectforeground=WHITE)
        style.map("TEntry", bordercolor=[("focus", PINK)])
        style.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=WHITE,
                        arrowcolor=PINK, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                        selectbackground=FIELD, selectforeground=WHITE, padding=(8, 5))
        style.map("TCombobox", fieldbackground=[("readonly", FIELD)],
                  foreground=[("readonly", WHITE)], bordercolor=[("focus", PINK)])
        style.configure("TSpinbox", fieldbackground=FIELD, background=FIELD, foreground=WHITE,
                        arrowcolor=PINK, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                        insertcolor=PINK, padding=(7, 5))
        style.map("TSpinbox", bordercolor=[("focus", PINK)])
        style.configure("TCheckbutton", background=PANEL, foreground=MUTED, indicatorbackground=FIELD,
                        indicatorforeground=PINK, bordercolor=LINE, font=("Segoe UI", 9), padding=(0, 3))
        style.map("TCheckbutton", background=[("active", PANEL)], foreground=[("active", WHITE)],
                  indicatorbackground=[("selected", PINK), ("active", "#5c2847")])
        style.configure("Treeview", background="#160d1b", fieldbackground="#160d1b", foreground=WHITE,
                        rowheight=31, borderwidth=0, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", background="#30172d", foreground=PALE,
                        font=("Segoe UI", 9, "bold"), padding=(10, 9), relief="flat", borderwidth=0)
        style.map("Treeview", background=[("selected", "#773453")], foreground=[("selected", WHITE)])
        style.map("Treeview.Heading", background=[("active", "#542541")])
        style.configure("TScrollbar", background="#6b3452", troughcolor="#170d19", borderwidth=0,
                        arrowcolor=PINK, lightcolor="#6b3452", darkcolor="#6b3452", arrowsize=11)
        style.configure("TProgressbar", troughcolor=FIELD, background=PINK, bordercolor=FIELD,
                        lightcolor=PINK, darkcolor=PINK, thickness=3)
        self.option_add("*TCombobox*Listbox.background", FIELD)
        self.option_add("*TCombobox*Listbox.foreground", WHITE)
        self.option_add("*TCombobox*Listbox.selectBackground", "#773453")
        self.option_add("*TCombobox*Listbox.selectForeground", WHITE)

    def _dark_titlebar(self):
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes
            get_parent = ctypes.windll.user32.GetParent
            get_parent.argtypes = [wintypes.HWND]
            get_parent.restype = wintypes.HWND
            hwnd = get_parent(self.winfo_id())
            value = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(value), ctypes.sizeof(value))
        except (AttributeError, OSError):
            pass

    @staticmethod
    def _star(canvas, x, y, size, color=PINK):
        canvas.create_polygon(x, y-size, x+size*.22, y-size*.22, x+size, y,
                              x+size*.22, y+size*.22, x, y+size, x-size*.22, y+size*.22,
                              x-size, y, x-size*.22, y-size*.22, fill=color, outline="")

    @staticmethod
    def _heart(canvas, x, y, unit=3):
        shape = ("0110110", "1111111", "1111111", "0111110", "0011100", "0001000")
        for row, pixels in enumerate(shape):
            for col, pixel in enumerate(pixels):
                if pixel == "1":
                    canvas.create_rectangle(x+col*unit, y+row*unit, x+(col+1)*unit, y+(row+1)*unit, fill=PINK, outline="")

    def _build_landing(self):
        self.landing = tk.Canvas(self, background="#150b12", highlightthickness=0)
        self.landing.place(x=0, y=0, relwidth=1, relheight=1)
        self.enter_btn = ttk.Button(self.landing, text="START SCRAPING  ↗", style="Landing.Primary.TButton", command=self._show_workspace)
        self.landing_demo_btn = ttk.Button(self.landing, text="TRY A DEMO", style="Landing.TButton", command=self._open_demo)
        self.landing.bind("<Configure>", lambda _: self._schedule_paint("landing", self._paint_landing))

    def _schedule_paint(self, key, callback):
        previous = self._resize_jobs.get(key)
        if previous:
            self.after_cancel(previous)
        self._resize_jobs[key] = self.after(65, lambda: self._paint_once(key, callback))

    def _paint_once(self, key, callback):
        self._resize_jobs.pop(key, None)
        callback()

    def _paint_landing(self):
        if self.current_screen != "landing":
            return
        c = self.landing
        w, h = max(2, c.winfo_width()), max(2, c.winfo_height())
        c.delete("all")
        rng = random.Random(46)
        for _ in range(115):
            x, y = rng.randrange(w), rng.randrange(h)
            size = rng.choice((1, 1, 1, 2))
            c.create_rectangle(x, y, x+size, y+size, fill=rng.choice(("#56303e", "#865068", "#bc8d9f")), outline="")
        for y in range(0, h, 5):
            c.create_line(0, y, w, y, fill="#1b0d17")

        def mesh_y(x, depth):
            mountains = math.exp(-((x-w*.04)/(w*.24))**2) + .90*math.exp(-((x-w*.90)/(w*.26))**2)
            return h*.75 + depth**1.45*h*.39 - h*.19*mountains + math.sin(x/w*8+depth*2)*h*.018

        for j in range(19):
            depth = j/18
            points = []
            for i in range(85):
                x = i*w/84
                points.extend((x, mesh_y(x, depth)))
            c.create_line(*points, fill="#a44076" if j < 10 else "#e060a5", width=1, smooth=True)
        for j in range(-4, 39):
            points = []
            for i in range(30):
                depth = i/29
                x = w*.5+(j/34-.5)*w*(.70+depth*.65)
                points.extend((x, mesh_y(x, depth)))
            c.create_line(*points, fill="#b74380", width=1, smooth=True)

        for i in range(3):
            self._heart(c, 30+i*29, 28, 3)
        c.create_text(125, 36, anchor="w", text="CURIOSITY: UNLIMITED", fill=PALE, font=(self.pixel_font, 6))
        c.create_rectangle(w-66, 28, w-31, 42, outline=PINK, width=2)
        c.create_rectangle(w-29, 32, w-25, 38, fill=PINK, outline="")
        for i in range(3):
            c.create_rectangle(w-61+i*10, 32, w-55+i*10, 38, fill=PINK, outline="")

        cx = w/2
        c.create_text(cx, h*.245, text="HELLO, CURIOUS HUMAN", fill=PINK, font=(self.pixel_font, 8))
        c.create_text(cx, h*.310, text="WELCOME TO", fill=PALE, font=(self.pixel_font, 12))
        wordmark = ImageOps.contain(self._wordmark, (max(1, int(min(740, w*.60))), max(1, int(h*.18))), Image.Resampling.LANCZOS)
        self._landing_wordmark_photo = ImageTk.PhotoImage(wordmark, master=self)
        c.create_image(cx, h*.425, image=self._landing_wordmark_photo, tags="SCRIPY")
        self._star(c, cx-w*.34, h*.425, 13)
        self._star(c, cx+w*.34, h*.425, 13)
        c.create_text(cx, h*.535, text="Find it. Collect it. Make it yours.", fill="#e5b7ce", font=("Segoe UI", 12))
        c.create_window(cx-92, h*.635, window=self.enter_btn, width=194, height=43)
        c.create_window(cx+116, h*.635, window=self.landing_demo_btn, width=160, height=43)
        c.create_text(cx, h*.705, text="PRODUCTS  /  LINKS  /  TABLES  /  AND MORE", fill="#b987a1", font=(self.pixel_font, 6))
        c.create_rectangle(cx-157, h-43, cx+157, h-14, fill="#1b0b17", outline="#613047")
        c.create_text(cx, h-28, text="EXPLORE  ✦  COLLECT  ✦  EXPORT", fill=PALE, font=(self.pixel_font, 7))
        c.create_text(30, h-27, anchor="w", text="SCRIPY / NEON EDITION", fill="#d78bae", font=(self.pixel_font, 6))
        c.create_text(w-30, h-27, anchor="e", text="PRESS ENTER TO START", fill="#d78bae", font=(self.pixel_font, 6))

    def _show_landing(self):
        self.current_screen = "landing"
        tk.Misc.tkraise(self.landing)
        self.enter_btn.focus_set()
        self._paint_landing()

    def _show_workspace(self):
        self.current_screen = "workspace"
        tk.Misc.tkraise(self.workspace)
        self._paint_workspace()
        self.url_entry.focus_set()

    def _landing_enter(self, _event):
        if self.current_screen == "landing":
            self._show_workspace()
            return "break"

    def _focus_source(self):
        self._show_workspace()
        self.url_entry.focus_set()
        self.url_entry.selection_range(0, "end")
        return "break"

    def _open_demo(self):
        self._show_workspace()
        self._demo()

    @staticmethod
    def _panel(parent):
        return tk.Frame(parent, background=PANEL, highlightbackground=LINE, highlightthickness=1)

    def _build_workspace(self):
        self.workspace = tk.Canvas(self, background=BG, highlightthickness=0)
        self.workspace.place(x=0, y=0, relwidth=1, relheight=1)
        self.workspace.bind("<Configure>", lambda _: self._schedule_paint("workspace", self._paint_workspace))
        self.sidebar = tk.Frame(self.workspace, background=BG)
        self._sidebar_wordmark_photo = ImageTk.PhotoImage(ImageOps.contain(self._wordmark, (135, 34), Image.Resampling.LANCZOS), master=self)
        brand = tk.Label(self.sidebar, text="SCRIPY", image=self._sidebar_wordmark_photo, background=BG)
        brand.pack(anchor="w", padx=20, pady=(27, 0))
        tk.Label(self.sidebar, text="YOUR DATA STUDIO", background=BG, foreground=MUTED, font=(MONO, 8)).pack(anchor="w", padx=23, pady=(2, 35))
        tk.Label(self.sidebar, text="W O R K S P A C E", background=BG, foreground="#986b84", font=(MONO, 8)).pack(anchor="w", padx=20, pady=(0, 10))
        for label, command, active in [("↗  Collect data", self._show_workspace, True), ("⌂  Start screen", self._show_landing, False)]:
            button = tk.Button(self.sidebar, text=label, command=command, anchor="w", relief="flat", borderwidth=0,
                               background="#382033" if active else BG, foreground=PALE if active else MUTED,
                               activebackground="#4c2540", activeforeground=WHITE, font=("Segoe UI", 10, "bold" if active else "normal"),
                               padx=12, pady=11, cursor="hand2", highlightthickness=1, highlightbackground=LINE if active else BG,
                               highlightcolor=PINK)
            button.pack(fill="x", padx=12, pady=3)
        self.exports_nav = tk.Button(self.sidebar, text="↓  Your exports", command=self._open_exports, anchor="w", relief="flat", borderwidth=0,
                                     background=BG, foreground=MUTED, activebackground="#4c2540", activeforeground=WHITE,
                                     disabledforeground="#725568", font=("Segoe UI", 10), padx=12, pady=11, cursor="hand2", state="disabled")
        self.exports_nav.pack(fill="x", padx=12, pady=3)
        footer = tk.Frame(self.sidebar, background=BG)
        footer.pack(side="bottom", fill="x", padx=20, pady=24)
        tk.Button(footer, text="?  How to use", command=self._help, background=BG, foreground=MUTED,
                  activebackground=BG, activeforeground=PINK, relief="flat", anchor="w", font=("Segoe UI", 10), cursor="hand2").pack(anchor="w", pady=(0, 18))
        self.engine_state = tk.StringVar(value="● READY TO EXPLORE")
        tk.Label(footer, textvariable=self.engine_state, background=BG, foreground=PINK, font=(MONO, 8)).pack(anchor="w")
        tk.Label(footer, text="V4.2  /  DESKTOP", background=BG, foreground="#795567", font=(MONO, 8)).pack(anchor="w", pady=(8, 0))

        self.source_panel = self._panel(self.workspace)
        self.source_panel.columnconfigure(0, weight=1)
        self.source_panel.rowconfigure(0, weight=1)
        self.source_canvas = tk.Canvas(self.source_panel, background=PANEL, highlightthickness=0)
        self.source_canvas.grid(row=0, column=0, sticky="nsew")
        self.source_scroll = ttk.Scrollbar(self.source_panel, orient="vertical", command=self.source_canvas.yview)
        self.source_canvas.configure(yscrollcommand=self.source_scroll.set)
        source = ttk.Frame(self.source_canvas, padding=(17, 15))
        self._source_form = source
        self._source_form_id = self.source_canvas.create_window(0, 0, anchor="nw", window=source)
        self.source_canvas.bind("<Configure>", self._source_viewport_changed)
        source.bind("<Configure>", lambda _: self._sync_source_scroll())
        self.bind_all("<MouseWheel>", self._source_wheel, add="+")
        source.columnconfigure(0, weight=1)
        ttk.Label(source, text="01 / SET YOUR SOURCE", style="Eyebrow.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(source, text="What will you find?", font=(self.display_font, 13)).grid(row=1, column=0, sticky="w", pady=(5, 15))
        url_heading = ttk.Frame(source)
        url_heading.grid(row=2, column=0, sticky="ew", pady=(0, 5))
        ttk.Label(url_heading, text="WEBSITE URL", style="Eyebrow.TLabel").pack(side="left")
        ttk.Button(url_heading, text="Try demo ↗", style="Small.TButton", command=self._demo).pack(side="right")
        self.url = tk.StringVar()
        self.url_entry = ttk.Entry(source, textvariable=self.url)
        self.url_entry.grid(row=3, column=0, sticky="ew")
        self.url_entry.bind("<Return>", lambda _: self._start())
        ttk.Label(source, text="Paste a public page address.", style="Muted.TLabel").grid(row=4, column=0, sticky="w", pady=(4, 10))
        self.mode = tk.StringVar(value="All data")
        self.method = tk.StringVar(value="Automatic (recommended)")
        self.pages = tk.StringVar(value="10")
        self.limit = tk.StringVar(value="10000")
        self.explore = tk.BooleanVar(value=False)
        self.respect_robots = tk.BooleanVar(value=False)
        for row, label, variable, values in [(5, "WHAT TO COLLECT", self.mode, MODES), (7, "HOW TO LOAD IT", self.method, ("Automatic (recommended)", "Standard web page", "JavaScript (browser)"))]:
            ttk.Label(source, text=label, style="Eyebrow.TLabel").grid(row=row, column=0, sticky="w", pady=(2, 5))
            ttk.Combobox(source, textvariable=variable, values=values, state="readonly", width=24).grid(row=row+1, column=0, sticky="ew", pady=(0, 10))
        limits = ttk.Frame(source)
        limits.grid(row=9, column=0, sticky="ew", pady=(0, 7))
        limits.columnconfigure((0, 1), weight=1)
        for col, label, variable, upper in [(0, "MAX PAGES", self.pages, 1000), (1, "MAX ROWS", self.limit, 100000)]:
            ttk.Label(limits, text=label, style="Eyebrow.TLabel").grid(row=0, column=col, sticky="w", pady=(0, 5), padx=(0 if col == 0 else 8, 0))
            ttk.Spinbox(limits, from_=1, to=upper, textvariable=variable, width=8).grid(row=1, column=col, sticky="ew", padx=(0, 8) if col == 0 else (0, 0))
        ttk.Checkbutton(source, text="Explore linked pages", variable=self.explore).grid(row=10, column=0, sticky="w")
        ttk.Checkbutton(source, text="Stop on robots rules", variable=self.respect_robots).grid(row=11, column=0, sticky="w")
        self.advanced_open = tk.BooleanVar(value=False)
        ttk.Checkbutton(source, text="Advanced options…", variable=self.advanced_open, command=self._toggle_advanced).grid(row=12, column=0, sticky="w", pady=(1, 10))
        actions = ttk.Frame(source)
        actions.grid(row=13, column=0, sticky="ew")
        actions.columnconfigure(0, weight=1)
        self.start_btn = ttk.Button(actions, text="COLLECT DATA  ↗", style="Primary.TButton", command=self._start)
        self.start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 7))
        self.stop_btn = ttk.Button(actions, text="STOP", command=self._stop, state="disabled")
        self.stop_btn.grid(row=0, column=1)
        self.progress = ttk.Progressbar(source, mode="indeterminate")
        self.progress.grid(row=14, column=0, sticky="ew", pady=(11, 8))
        self.status = tk.StringVar(value="Ready when you are. Start with a URL or the demo.")
        ttk.Label(source, textvariable=self.status, style="Muted.TLabel", wraplength=245, justify="left").grid(row=15, column=0, sticky="nw")

        self.result_panel = self._panel(self.workspace)
        result = ttk.Frame(self.result_panel, padding=(15, 13))
        result.pack(fill="both", expand=True)
        result.columnconfigure(0, weight=1)
        result.rowconfigure(2, weight=1)
        heading = ttk.Frame(result)
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        titles = ttk.Frame(heading)
        titles.pack(side="left")
        ttk.Label(titles, text="02 / YOUR COLLECTION", style="Eyebrow.TLabel").pack(anchor="w")
        self.count = tk.StringVar(value="No records yet. The next discovery is yours.")
        ttk.Label(titles, textvariable=self.count, style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
        self.export_json_btn = ttk.Button(heading, text="JSON ↓", style="Small.TButton", command=lambda: self._export("json"), state="disabled")
        self.export_json_btn.pack(side="right")
        self.export_btn = ttk.Button(heading, text="CSV ↓", style="Small.TButton", command=lambda: self._export("csv"), state="disabled")
        self.export_btn.pack(side="right", padx=(8, 6))
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self._refresh_preview())
        filter_row = ttk.Frame(result)
        filter_row.grid(row=1, column=0, sticky="ew", pady=(0, 11))
        ttk.Label(filter_row, text="FILTER", style="Eyebrow.TLabel").pack(side="left", padx=(0, 10))
        ttk.Entry(filter_row, textvariable=self.search).pack(side="left", fill="x", expand=True)
        self.table_frame = ttk.Frame(result)
        self.table_frame.grid(row=2, column=0, sticky="nsew")
        self.table_frame.columnconfigure(0, weight=1)
        self.table_frame.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(self.table_frame, show="headings", selectmode="browse")
        self.table.grid(row=0, column=0, sticky="nsew")
        self.table.tag_configure("odd", background="#201124")
        self.table.tag_configure("even", background="#160d1b")
        self.y_scroll = ttk.Scrollbar(self.table_frame, orient="vertical", command=self.table.yview)
        self.y_scroll.grid(row=0, column=1, sticky="ns")
        self.x_scroll = ttk.Scrollbar(self.table_frame, orient="horizontal", command=self.table.xview)
        self.x_scroll.grid(row=1, column=0, sticky="ew")
        self.table.configure(yscrollcommand=self.y_scroll.set, xscrollcommand=self.x_scroll.set)
        self.table.bind("<Double-1>", self._view_row)
        self.table.bind("<Return>", self._view_row)
        self.empty_canvas = tk.Canvas(self.table_frame, background="#160d1b", highlightthickness=0)
        self.empty_canvas.grid(row=0, column=0, sticky="nsew")
        self.empty_canvas.bind("<Configure>", lambda _: self._schedule_paint("empty", self._paint_empty))
        self.empty_message = "THE WEB IS WAITING."
        self.empty_hint = "Choose a source and start your collection."
        self.y_scroll.grid_remove()
        self.x_scroll.grid_remove()
        ttk.Label(result, text="Double-click for details  ·  Preview: 500 rows  ·  Export: all matches", style="Muted.TLabel").grid(row=3, column=0, sticky="w", pady=(9, 0))

        self.activity_panel = self._panel(self.workspace)
        activity_heading = ttk.Frame(self.activity_panel, padding=(13, 8, 13, 0))
        activity_heading.pack(fill="x")
        ttk.Label(activity_heading, text="A C T I V I T Y", style="Eyebrow.TLabel").pack(side="left")
        ttk.Label(activity_heading, text="YOUR COLLECTION, AS IT HAPPENS", style="Muted.TLabel", font=(MONO, 8)).pack(side="right")
        self.log_box = tk.Text(self.activity_panel, height=3, wrap="word", state="disabled", font=(MONO, 9), relief="flat",
                               background="#110b15", foreground="#d3aec3", insertbackground=PINK, selectbackground="#773453", padx=9, pady=6)
        self.log_box.pack(fill="both", expand=True, padx=9, pady=(5, 9))
        self.maximum_btn = ttk.Button(self.workspace, text="✦  Maximum data", command=self._maximum)
        self._sidebar_id = self.workspace.create_window(0, 0, window=self.sidebar, anchor="nw")
        self._source_id = self.workspace.create_window(0, 0, window=self.source_panel, anchor="nw")
        self._result_id = self.workspace.create_window(0, 0, window=self.result_panel, anchor="nw")
        self._activity_id = self.workspace.create_window(0, 0, window=self.activity_panel, anchor="nw")
        self._maximum_id = self.workspace.create_window(0, 0, window=self.maximum_btn, anchor="ne")
        self._build_advanced()

    def _source_viewport_changed(self, event):
        self.source_canvas.itemconfigure(self._source_form_id, width=event.width)
        self._sync_source_scroll()

    def _sync_source_scroll(self):
        self.source_canvas.configure(scrollregion=self.source_canvas.bbox("all"))
        if self._source_form.winfo_reqheight() > self.source_canvas.winfo_height()+2:
            self.source_scroll.grid(row=0, column=1, sticky="ns")
        else:
            self.source_scroll.grid_remove()
            self.source_canvas.yview_moveto(0)

    def _source_wheel(self, event):
        if str(event.widget).startswith(str(self.source_canvas)) and event.widget.winfo_class() not in ("TCombobox", "TSpinbox"):
            if self._source_form.winfo_reqheight() > self.source_canvas.winfo_height():
                self.source_canvas.yview_scroll(-int(event.delta/120), "units")
                return "break"

    def _paint_workspace(self):
        if self.current_screen != "workspace":
            return
        c = self.workspace
        w, h = c.winfo_width(), c.winfo_height()
        if w < 10 or h < 10:
            return
        sidebar = 170 if w >= 1100 else 150
        margin = 22
        left = sidebar+margin
        source_width = 300 if w >= 1100 else 280
        right = left+source_width+16
        right_width = w-right-margin
        top = 111
        body_height = max(390, h-top-20)
        activity_height = 112
        result_height = body_height-activity_height-12
        if self._workspace_size != (w, h):
            cover = ImageOps.fit(self._art, (w, h), method=Image.Resampling.LANCZOS, centering=(.50, .45))
            self._backdrop_image = Image.blend(cover, Image.new("RGB", (w, h), "#0f0712"), .56)
            self._backdrop_photo = ImageTk.PhotoImage(self._backdrop_image, master=self)
            c.delete("background")
            c.create_image(0, 0, image=self._backdrop_photo, anchor="nw", tags="background")
            c.tag_lower("background")
            self._workspace_size = (w, h)
        c.coords(self._sidebar_id, 0, 0)
        c.itemconfigure(self._sidebar_id, width=sidebar, height=h)
        for item, x, y, width, height in [(self._source_id, left, top, source_width, body_height),
                                           (self._result_id, right, top, right_width, result_height),
                                           (self._activity_id, right, top+result_height+12, right_width, activity_height)]:
            c.coords(item, x, y)
            c.itemconfigure(item, width=width, height=height)
        c.coords(self._maximum_id, w-margin, 47)
        c.itemconfigure(self._maximum_id, width=151, height=37)
        c.delete("decoration")
        c.create_line(sidebar, 0, sidebar, h, fill=LINE, tags="decoration")
        c.create_text(left, 23, anchor="nw", text="EXPLORE / COLLECT / EXPORT", fill=PINK, font=(MONO, 9, "bold"), tags="decoration")
        c.create_text(left, 43, anchor="nw", text="Let's find something.", fill=WHITE, font=(self.display_font, 23), tags="decoration")
        self._schedule_paint("empty", self._paint_empty)

    def _paint_empty(self):
        if self.current_screen != "workspace" or self.visible_rows:
            return
        c = self.empty_canvas
        w, h = c.winfo_width(), c.winfo_height()
        if w < 5 or h < 5:
            return
        c.delete("all")
        if self._backdrop_image is not None:
            x = c.winfo_rootx()-self.workspace.winfo_rootx()
            y = c.winfo_rooty()-self.workspace.winfo_rooty()
            crop = self._backdrop_image.crop((x, y, x+w, y+h))
            self._empty_photo = ImageTk.PhotoImage(crop, master=self)
            c.create_image(0, 0, image=self._empty_photo, anchor="nw")
        cx, cy = w/2, h/2-15
        c.create_oval(cx-29, cy-62, cx+29, cy-4, outline="#8e466d", width=1)
        self._star(c, cx, cy-33, 17, PALE)
        c.create_rectangle(cx-173, cy+12, cx+173, cy+82, fill="#160c19", outline=LINE)
        c.create_text(cx, cy+34, text=self.empty_message, fill=PALE, font=(MONO, 14, "bold"))
        c.create_text(cx, cy+62, text=self.empty_hint, fill=MUTED, font=("Segoe UI", 10))

    def _build_advanced(self):
        self.advanced_window = tk.Toplevel(self)
        self.advanced_window.withdraw()
        self.advanced_window.title("Scripy • Advanced options")
        self.advanced_window.configure(background=BG)
        self.advanced_window.geometry("610x455")
        self.advanced_window.resizable(False, False)
        self.advanced_window.transient(self)
        self.advanced_window.protocol("WM_DELETE_WINDOW", self._hide_advanced)
        self.advanced = ttk.Frame(self.advanced_window, padding=24)
        self.advanced.pack(fill="both", expand=True)
        self.advanced.columnconfigure(1, weight=1)
        ttk.Label(self.advanced, text="FINE-TUNE YOUR COLLECTION", style="Eyebrow.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(self.advanced, text="A little more control.", font=("Segoe UI", 21, "bold")).grid(row=1, column=0, columnspan=2, sticky="w", pady=(5, 6))
        ttk.Label(self.advanced, text="Changes apply to your next collection.", style="Muted.TLabel").grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 17))
        self.selector = tk.StringVar()
        self.next_selector = tk.StringVar()
        self.delay = tk.StringVar(value="1")
        self.timeout = tk.StringVar(value="20")
        self.headless = tk.BooleanVar(value=True)
        self.scrolls = tk.StringVar(value="20")
        self.scroll_wait = tk.StringVar(value="1")
        self.depth = tk.StringVar(value="2")
        for row, label, variable in [(3, "Content CSS selector", self.selector), (4, "Next-page CSS selector", self.next_selector)]:
            ttk.Label(self.advanced, text=label).grid(row=row, column=0, sticky="w", padx=(0, 16), pady=5)
            ttk.Entry(self.advanced, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=5)
        numbers = ttk.Frame(self.advanced)
        numbers.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(12, 7))
        for index, (label, variable) in enumerate([("Page delay (s)", self.delay), ("Timeout (s)", self.timeout), ("Scroll steps", self.scrolls), ("Scroll wait (s)", self.scroll_wait), ("Explore depth", self.depth)]):
            col, row = index % 3, (index//3)*2
            ttk.Label(numbers, text=label, style="Muted.TLabel").grid(row=row, column=col, sticky="w", padx=(0, 20), pady=(3, 4))
            ttk.Entry(numbers, textvariable=variable, width=13).grid(row=row+1, column=col, sticky="w", padx=(0, 20), pady=(0, 9))
        ttk.Checkbutton(self.advanced, text="Hide browser window", variable=self.headless).grid(row=6, column=0, sticky="w", pady=6)
        ttk.Button(self.advanced, text="DONE  ↗", style="Primary.TButton", command=self._hide_advanced).grid(row=6, column=1, sticky="e")

    def _toggle_advanced(self):
        if self.advanced_open.get():
            self.advanced_window.deiconify()
            self.advanced_window.lift()
        else:
            self.advanced_window.withdraw()

    def _hide_advanced(self):
        self.advanced_open.set(False)
        self.advanced_window.withdraw()

    def _help(self):
        win = tk.Toplevel(self)
        win.title("Scripy • Your first collection")
        win.configure(background=PANEL)
        win.geometry("650x550")
        win.transient(self)
        ttk.Label(win, text="A QUICK START", style="Eyebrow.TLabel").pack(anchor="w", padx=24, pady=(24, 8))
        ttk.Label(win, text="From a page to possibilities.", font=("Segoe UI", 21, "bold")).pack(anchor="w", padx=24, pady=(0, 14))
        body = tk.Text(win, wrap="word", background=PANEL, foreground=WHITE, selectbackground="#773453", relief="flat", font=("Segoe UI", 11), padx=24, pady=8)
        body.pack(fill="both", expand=True)
        body.tag_configure("heading", foreground=PINK, font=("Segoe UI", 11, "bold"), spacing1=10, spacing3=5)
        for heading, text in [
            ("01  CHOOSE A SOURCE", "Paste a public web page URL, or use Try a demo. Maximum data selects all data types, linked-page exploration, automatic browser rendering, 25 pages and 25,000 rows."),
            ("02  COLLECT & REVIEW", "Click Collect data. Filter the preview, double-click a row for its full contents, then export CSV or JSON. JSON is convenient for mixed data types. Every matching row is exported, beyond the 500-row preview."),
            ("03  MAKE IT YOURS", "Advanced options control selectors, delays, browser scrolling and exploration depth. Automatic page loading tries the browser for JavaScript content. Chrome or Edge must be installed."),
            ("A FEW THINGS TO KNOW", "Stop keeps completed rows. Next links are prioritized; exploration stays on the same website and skips common account/cart/action links. Robots rules are advisory unless Stop on robots rules is checked. Login walls and access checks can still prevent collection."),
            ("YOUR WORK STAYS HERE", "Start screen takes you back to the neon menu without clearing your collection. Ctrl+L focuses the URL. Alt+Home returns to the start screen. Your exports opens the most recently used export folder."),
        ]:
            body.insert("end", heading+"\n", "heading")
            body.insert("end", text+"\n\n")
        body.configure(state="disabled")

    def _view_row(self, _event=None):
        selected = self.table.selection()
        if not selected:
            return
        row = self.visible_rows[int(selected[0])]
        win = tk.Toplevel(self)
        win.title("Scripy • Row details")
        win.geometry("720x520")
        win.configure(background=PANEL)
        ttk.Label(win, text="A CLOSER LOOK", style="Eyebrow.TLabel").pack(anchor="w", padx=22, pady=(22, 10))
        text = tk.Text(win, wrap="word", padx=22, pady=10, font=("Segoe UI", 11), background=PANEL, foreground=WHITE, relief="flat", selectbackground="#773453")
        scrollbar = ttk.Scrollbar(win, orient="vertical", command=text.yview)
        scrollbar.pack(side="right", fill="y")
        text.configure(yscrollcommand=scrollbar.set)
        text.pack(fill="both", expand=True)
        text.tag_configure("key", foreground=PINK, font=(MONO, 10, "bold"))
        for key, value in row.items():
            text.insert("end", f"{key.upper()}\n", "key")
            text.insert("end", f"{value}\n\n")
        text.configure(state="disabled")

    def _open_exports(self):
        if self.last_export:
            if sys.platform == "win32":
                os.startfile(str(self.last_export.parent))
            else:
                import webbrowser
                webbrowser.open(self.last_export.parent.as_uri())

    def _refresh_preview(self):
        needle = self.search.get().casefold()
        self.visible_rows = [row for row in self.records if not needle or any(needle in str(value).casefold() for value in row.values())]
        columns = list(dict.fromkeys(key for row in self.records for key in row))
        self.table.delete(*self.table.get_children())
        ids = [f"c{i}" for i in range(len(columns))]
        self.table.configure(columns=ids)
        self.columns = columns
        for cid, label in zip(ids, columns):
            self.table.heading(cid, text=label)
            self.table.column(cid, width=240 if label in ("Title", "Text", "URL", "Source URL") else 135, minwidth=80, stretch=False)
        for index, row in enumerate(self.visible_rows[:500]):
            self.table.insert("", "end", iid=str(index), values=[str(row.get(key, ""))[:300].replace("\n", " ") for key in columns], tags=("odd" if index % 2 else "even",))
        self.count.set(f"{len(self.visible_rows):,} of {len(self.records):,} records")
        for button in (self.export_btn, self.export_json_btn):
            button.configure(state="normal" if self.visible_rows else "disabled")
        if self.visible_rows:
            self.empty_canvas.grid_remove()
            self.y_scroll.grid()
            self.x_scroll.grid()
        else:
            self.empty_message = "NO MATCHES. YET." if self.records else "THE WEB IS WAITING."
            self.empty_hint = "Try a different filter to find your records." if self.records else "Choose a source and start your collection."
            self.y_scroll.grid_remove()
            self.x_scroll.grid_remove()
            self.empty_canvas.grid()
            tk.Misc.tkraise(self.empty_canvas)
            self._paint_empty()

    def _export(self, fmt="csv"):
        rows = list(self.visible_rows)
        if not rows:
            return
        path = filedialog.asksaveasfilename(parent=self, title=f"Export {len(rows):,} matching records",
                    defaultextension=f".{fmt}", filetypes=[("CSV spreadsheet" if fmt == "csv" else "JSON data", f"*.{fmt}")],
                    initialfile=f"Scripy_{datetime.now():%Y%m%d_%H%M%S}.{fmt}")
        if not path:
            return
        try:
            export_records(rows, Path(path))
            self.last_export = Path(path).absolute()
            self.exports_nav.configure(state="normal")
            self._log(f"Saved {len(rows):,} records to {path}")
            self.status.set(f"Exported {len(rows):,} records. Find the file in Your exports.")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not save", f"{exc}\n\nChoose a writable folder and close the file if it is open in Excel.", parent=self)


    def _demo(self):
        self.url.set("https://books.toscrape.com/")
        self.mode.set("Products")
        self.pages.set("2")
        self.method.set("Standard web page")
        self.selector.set("")
        self.next_selector.set("")
        self.explore.set(False)
        self._log("Demo selected: a public practice bookshop. Click Start collecting.")

    def _maximum(self):
        self.mode.set("All data")
        self.method.set("Automatic (recommended)")
        self.pages.set("25")
        self.limit.set("25000")
        self.scrolls.set("30")
        self.depth.set("2")
        self.explore.set(True)
        self.respect_robots.set(False)
        self.selector.set("")
        self.next_selector.set("")
        self._log("Maximum data selected: all data types, automatic browser rendering, up to 25 pages / 25,000 rows, 30 scroll steps and linked pages to depth 2. Click Start collecting.")

    def _log(self, text):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"{datetime.now():%H:%M:%S}  {text}\n")
        if int(self.log_box.index("end-1c").split(".")[0]) > 300:
            self.log_box.delete("1.0", "100.0")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _start(self):
        self._show_workspace()
        if self.worker and self.worker.is_alive():
            return
        try:
            config = ScrapeConfig(url=self.url.get(), mode=self.mode.get(), max_pages=int(self.pages.get()), max_records=int(self.limit.get()), delay=float(self.delay.get()), timeout=float(self.timeout.get()), selector=self.selector.get().strip(), next_selector=self.next_selector.get().strip(), browser=self.method.get().startswith("JavaScript"), headless=self.headless.get(), auto_browser=self.method.get().startswith("Automatic"), respect_robots=self.respect_robots.get(), explore=self.explore.get(), max_depth=int(self.depth.get()), scroll_steps=int(self.scrolls.get()), scroll_wait=float(self.scroll_wait.get()))
        except (ValueError, ScrapeError) as exc:
            messagebox.showerror("Check your settings", str(exc), parent=self)
            return
        self.url.set(config.url)
        self.records = []
        self.search.set("")
        self._refresh_preview()
        self.stop_event = threading.Event()
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.progress.start(12)
        self.engine_state.set("● COLLECTING")
        self.status.set("Collecting… You can stop and keep completed pages")
        # Snapshot settings on the Tk thread. Workers only use the queue.
        self.worker = threading.Thread(target=self._run, args=(config, self.stop_event), daemon=True)
        self.worker.start()

    def _run(self, config, stop):
        try:
            result = Scraper(config, stop=stop, log=lambda text: self.events.put(("log", text)), on_records=lambda rows: self.events.put(("rows", rows))).run()
            self.events.put(("done", result))
        except Exception as exc:
            self.events.put(("error", str(exc)))

    def _drain_events(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "rows":
                    self.records.extend(payload)
                    self._refresh_preview()
                elif kind == "done":
                    self._finish()
                    state = "Stopped" if payload.cancelled else ("Finished with a warning" if payload.errors else "Finished")
                    self.status.set(f"{state} • {len(self.records):,} rows • {payload.pages} pages")
                    from collections import Counter
                    counts = Counter(row.get("Type", "Other") for row in self.records)
                    if counts:
                        self._log("Result types: " + ", ".join(f"{value:,} {key}" for key, value in counts.items()))
                    if payload.errors:
                        self._log(f"{len(payload.errors)} page issue(s). Export includes only successfully collected data; see the earlier messages for unavailable content.")
                    if not self.records and not payload.cancelled:
                        self._log("No rows found. Try a different extraction mode, clear your selector, or choose JavaScript (browser).")
                elif kind == "error":
                    self._finish()
                    self.status.set("Could not finish • See the message below")
                    self._log(payload)
                    if not self.closing:
                        messagebox.showerror("Collection interrupted", payload, parent=self)
        except queue.Empty:
            pass
        if self.closing and (not self.worker or not self.worker.is_alive()):
            self.destroy()
            return
        self.after(80, self._drain_events)

    def _finish(self):
        self.progress.stop()
        self.engine_state.set("● READY TO EXPLORE")
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")

    def _stop(self):
        self.stop_event.set()
        self.engine_state.set("● STOPPING")
        self.stop_btn.configure(state="disabled")
        self.status.set("Stopping after the current request…")
        self._log("Stop requested. Completed rows remain available to export.")

    def _close(self):
        if self.worker and self.worker.is_alive():
            self.closing = True
            self._stop()
            self.status.set("Closing safely… Waiting for the current request")
        else:
            self.destroy()
