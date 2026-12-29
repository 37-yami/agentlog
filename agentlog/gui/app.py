"""agentlog GUI: the AgentLogGUI window and its single-instance main().

A window to control the agentlog daemon (status / start / stop / restart),
toggle logon autostart, browse & open the exported files, and trigger a
manual scan. The window can be minimized to the system tray (via a ctypes
tray icon, no third-party dependencies).

Everything reuses the agentlog package, so the CLI and this GUI stay in
sync. Run:  python agentlog_gui.py
"""

import os
import sys
import json
import ctypes
import threading
import queue
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import agentlog as core  # reuse cmd_*/scan_once/paths
from agentlog import config
from agentlog.clients import export_client
from agentlog.gui import theme
from agentlog.gui.sessions import collect_sessions
from agentlog.gui.tray import build_tray

OUTPUT_ROOT = core.OUTPUT_ROOT
ICON_PATH = core.ICON_PATH  # optional .ico next to the script
GUI_CFG = os.path.join(core.HERE, "agentlog_gui.json")


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------
class AgentLogGUI:
    def __init__(self, root):
        self.root = root
        root.title("agentlog - 对话记录守护")
        root.geometry("1120x760")
        root.minsize(940, 640)

        self.tray_teardown = None
        if os.path.exists(ICON_PATH):
            try:
                root.iconbitmap(ICON_PATH)
            except Exception:
                pass
        # dark theme; background is user-selectable and persisted
        cfg = self._load_gui_cfg()
        self.bg_color = cfg.get("bg_color") or theme.CONTENT
        try:
            rgb = root.winfo_rgb(self.bg_color)
            self.bg_color = "#%02x%02x%02x" % tuple(channel // 257 for channel in rgb)
        except (tk.TclError, TypeError):
            self.bg_color = theme.CONTENT
        self.bg_dim = self._number(cfg.get("bg_dim"), .28, 0, .85)
        self.panel_opacity = self._number(cfg.get("panel_opacity"), .88, .72, 1)
        self.bg_fit = cfg.get("bg_fit", "cover")
        self._surface = (theme.CARD, theme.CARD_IN)
        self._session_cache = None
        self._session_loading = False
        self._session_job = None
        self._search_jobs = {}
        bg_mode = cfg.get("bg_mode") or (
            "image" if cfg.get("bg_image") else "generated")
        self.wallpaper = theme.Wallpaper(path=cfg.get("bg_image") or None,
                                         mode=bg_mode)
        self._cards = []
        self._wp_label = tk.Label(self.root, bd=0)
        self._wp_label.place(x=0, y=0, relwidth=1, relheight=1)
        self._wp_job = None
        self._apply_theme()
        self._build_widgets()
        for card in self._cards:
            card.set_root_win(self.root)
        self.root.bind("<Configure>", self._on_resized)
        # first paint fallback: <Configure> can fire before geometry is
        # settled, so schedule an unconditional repaint shortly
        self.root.after(150, self._repaint_wallpaper)
        self.refresh_status()
        self.refresh_exports()
        # refresh status periodically
        self._timer = self.root.after(3000, self._tick)

        # minimize-to-tray instead of quitting
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<Control-f>", self._focus_search)
        root.bind("<F5>", lambda e: self.refresh_all())

    @staticmethod
    def _number(value, default, low, high):
        try:
            return max(low, min(high, float(value)))
        except (TypeError, ValueError):
            return default

    # ---- background color ----
    def _load_gui_cfg(self):
        try:
            with open(GUI_CFG, encoding="utf-8") as fh:
                value = json.load(fh)
                return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_gui_cfg(self, **kv):
        cfg = self._load_gui_cfg()
        if cfg == {**cfg, **kv}:
            return
        cfg.update(kv)
        try:
            with open(GUI_CFG + ".tmp", "w", encoding="utf-8") as fh:
                json.dump(cfg, fh, ensure_ascii=False, indent=2)
            os.replace(GUI_CFG + ".tmp", GUI_CFG)
        except OSError:
            if hasattr(self, "hint"):
                self.hint.set("外观已应用，但设置未能保存，请检查目录写入权限。")

    def _apply_theme(self):
        self.bg_color = theme.apply_dark_theme(self.root, self.bg_color)
        self._wp_label.configure(bg=self.bg_color)
        self._repaint_wallpaper()

    def _on_resized(self, e):
        if e.widget is not self.root:
            return
        if self._wp_job:
            self.root.after_cancel(self._wp_job)
        self._wp_job = self.root.after(120, self._repaint_wallpaper)

    def _repaint_wallpaper(self):
        if self._wp_job:
            self.root.after_cancel(self._wp_job)
        self._wp_job = None
        photo = self.wallpaper.photo(self.root.winfo_width(),
                                     self.root.winfo_height(), dim=self.bg_dim,
                                     fit=self.bg_fit)
        if photo is not None:
            self._wp_label.configure(image=photo, bg=self.bg_color)
            self._wp_label.image = photo
        else:
            self._wp_label.configure(image="", bg=self.bg_color)
            self._wp_label.image = None
        surface = self.wallpaper.fusion_colors(self.panel_opacity)
        self._surface = surface or (theme.blend(self.bg_color, theme.CARD, self.panel_opacity),
                                    theme.blend(self.bg_color, theme.CARD_IN, self.panel_opacity))
        theme.apply_dark_theme(self.root, self.bg_color, self._surface)
        for card in getattr(self, "_cards", []):
            card.refresh_wallpaper(photo if photo is not None else None)
            self._recolor_frames(card.inner)
            card.set_colors(bg=self.bg_color, surface=self._surface[0])
        if hasattr(self, "hero"):
            self.hero.itemconfigure(self._hero_bg, image=photo or "")
            self.hero.coords(self._hero_bg, 0, -self.hero.winfo_y())
            self.hero.configure(bg=self.bg_color)
        if self.wallpaper.error and hasattr(self, "hint"):
            self.hint.set("背景图片无法读取，已显示默认背景。请在「外观」中重新选择图片。")

    def _recolor_frames(self, widget):
        if isinstance(widget, tk.Frame):
            widget.configure(bg=self._surface[0])
        for child in widget.winfo_children():
            self._recolor_frames(child)

    def set_background(self, color):
        self.bg_color = color
        self.wallpaper = theme.Wallpaper(mode="solid")
        self._apply_theme()
        self._save_gui_cfg(bg_color=color, bg_mode="solid", bg_image="")

    def set_background_image(self, path):
        candidate = theme.Wallpaper(path, mode="image")
        candidate.render(320, 180)
        if candidate.error:
            messagebox.showerror("无法使用这张图片", "图片不存在、已损坏或格式不受支持。\n请选择其他图片。",
                                 parent=self.root)
            return False
        self.wallpaper = candidate
        self._apply_theme()
        self._save_gui_cfg(bg_mode="image", bg_image=path)
        return True

    def set_default_background(self):
        self.wallpaper = theme.Wallpaper(mode="generated")
        self._apply_theme()
        self._save_gui_cfg(bg_mode="generated", bg_image="")

    def _card(self, **pack):
        """Wrap one layout region into a rounded card placed on the window
        background (image or solid color)."""
        card = theme.Card(self.root, bg=theme.CARD)
        card.pack(**pack)
        # guarantee at least one redraw once the packer has sized the card
        # (the <Configure> binding can fire before geometry settles)
        card.after_idle(card.redraw)
        self._cards.append(card)
        return card

    def pick_background(self):
        """Preview appearance locally; save only when Apply is pressed."""
        win = tk.Toplevel(self.root)
        win.title("外观设置")
        win.configure(bg=theme.CARD)
        win.transient(self.root)
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=24)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="让工作空间更像你", style="Title.TLabel").pack(anchor="w")
        ttk.Label(frm, text="先预览，再应用。背景和文字保持清晰。",
                  style="Sub.TLabel").pack(anchor="w", pady=(4, 16))
        candidate = {"wallpaper": theme.Wallpaper(self.wallpaper.path, self.wallpaper.mode),
                     "color": self.bg_color}
        preview = tk.Canvas(frm, width=460, height=210, highlightthickness=0)
        preview.pack(fill="x", pady=(0, 14))
        dim = tk.DoubleVar(value=self.bg_dim)
        opacity = tk.DoubleVar(value=self.panel_opacity)
        fit = tk.StringVar(value="填满窗口" if self.bg_fit == "cover" else "完整显示")
        note = tk.StringVar(value="图片居中等比显示；列表使用深色面板保证阅读对比。")

        def render(*_):
            wp = candidate["wallpaper"]
            if theme.luminance(candidate["color"]) > .55:
                candidate["color"] = theme.shade(candidate["color"], .5)
            preview.delete("all")
            preview.configure(bg=candidate["color"])
            photo = wp.photo(460, 210, dim.get(),
                             "cover" if fit.get() == "填满窗口" else "contain")
            preview.image = photo
            if photo:
                preview.create_image(0, 0, anchor="nw", image=photo)
            colors = wp.fusion_colors(opacity.get()) or (
                theme.blend(candidate["color"], theme.CARD, opacity.get()),
                theme.blend(candidate["color"], theme.CARD_IN, opacity.get()))
            preview.create_text(22, 24, text="agentlog / 工作空间", fill=theme.TEXT,
                                anchor="w", font=("Microsoft YaHei", 13, "bold"))
            preview.create_rectangle(20, 55, 440, 190, fill=colors[0], outline="")
            preview.create_text(36, 78, text="对话归档      文件列表 · 会话列表",
                                fill=theme.TEXT, anchor="w", font=theme.FONT)
            for y, text in ((113, "claude        project-notes.md"),
                            (147, "opencode   workspace-session.md")):
                preview.create_rectangle(32, y - 14, 428, y + 14,
                                         fill=colors[1], outline="")
                preview.create_text(42, y, text=text, fill=theme.SUB,
                                    anchor="w", font=theme.FONT)
            if wp.error:
                note.set("原背景无法读取，请重新选择；当前显示默认背景。")

        row = ttk.Frame(frm)
        row.pack(anchor="w")
        for color in theme.PRESET_COLORS:
            chip = tk.Canvas(row, width=34, height=24, bg=theme.CARD,
                             highlightthickness=1,
                             highlightbackground=theme.SUB, cursor="hand2")
            chip.create_rectangle(3, 3, 31, 21, fill=color, outline="")
            chip.pack(side="left", padx=5)
            def choose_color(e=None, c=color):
                candidate.update(wallpaper=theme.Wallpaper(mode="solid"), color=c)
                render()
            chip.bind("<Button-1>", choose_color)
        btns = ttk.Frame(frm)
        btns.pack(anchor="w", pady=(12, 16))

        def custom():
            from tkinter import colorchooser
            r = colorchooser.askcolor(parent=win,
                                      initialcolor=self.bg_color,
                                      title="选择背景颜色")
            if r and r[1]:
                candidate.update(wallpaper=theme.Wallpaper(mode="solid"), color=r[1])
                render()

        def custom_image():
            path = filedialog.askopenfilename(
                title="选择背景图片", parent=win,
                filetypes=[("图片", "*.jpg *.jpeg *.png *.bmp *.webp"),
                           ("所有文件", "*.*")])
            if path:
                wp = theme.Wallpaper(path, "image")
                wp.render(460, 210)
                if wp.error:
                    messagebox.showerror("图片无法读取", "请选择有效的图片文件。", parent=win)
                    return
                candidate["wallpaper"] = wp
                note.set(os.path.basename(path))
                render()

        if theme.HAS_PIL:
            ttk.Button(btns, text="自定义图片…",
                       command=custom_image).pack(side="left", padx=4)
        ttk.Button(btns, text="自定义颜色…", command=custom).pack(side="left",
                                                                 padx=4)
        def reset():
            candidate.update(wallpaper=theme.Wallpaper(mode="generated"), color=theme.CONTENT)
            dim.set(.28)
            opacity.set(.88)
            fit.set("填满窗口")
            render()
        ttk.Button(btns, text="默认背景", command=reset).pack(side="left", padx=4)
        settings = ttk.Frame(frm)
        settings.pack(fill="x")
        settings.columnconfigure(1, weight=1)
        for i, (label, variable, low, high) in enumerate((
                ("背景遮罩", dim, 0, .85), ("面板浓度", opacity, .72, 1))):
            ttk.Label(settings, text=label).grid(row=i, column=0, sticky="w", padx=(0, 16), pady=8)
            ttk.Scale(settings, from_=low, to=high, variable=variable,
                      command=render).grid(row=i, column=1, sticky="ew")
        ttk.Label(settings, text="图片适配").grid(row=2, column=0, sticky="w", pady=8)
        combo = ttk.Combobox(settings, textvariable=fit, values=("填满窗口", "完整显示"),
                             state="readonly", width=16)
        combo.grid(row=2, column=1, sticky="w")
        combo.bind("<<ComboboxSelected>>", render)
        ttk.Label(frm, textvariable=note, style="Sub.TLabel", wraplength=460).pack(
            anchor="w", pady=(12, 16))
        actions = ttk.Frame(frm)
        actions.pack(fill="x")

        def apply():
            self.wallpaper = candidate["wallpaper"]
            self.bg_color = candidate["color"]
            self.bg_dim, self.panel_opacity = dim.get(), opacity.get()
            self.bg_fit = "cover" if fit.get() == "填满窗口" else "contain"
            self._apply_theme()
            self._save_gui_cfg(bg_color=self.bg_color, bg_mode=self.wallpaper.mode,
                               bg_image=self.wallpaper.path or "", bg_dim=self.bg_dim,
                               panel_opacity=self.panel_opacity, bg_fit=self.bg_fit)
            win.destroy()

        ttk.Button(actions, text="应用外观", style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(actions, text="取消", command=win.destroy).pack(side="right", padx=8)
        win.bind("<Escape>", lambda e: win.destroy())
        render()
        win.update_idletasks()
        win.geometry(f"+{self.root.winfo_rootx() + 160}"
                     f"+{self.root.winfo_rooty() + 160}")
        win.grab_set()
        self.root.wait_window(win)

    def _build_widgets(self):
        self.hero = tk.Canvas(self.root, height=100, bg=self.bg_color,
                              highlightthickness=0, bd=0)
        self.hero.pack(fill="x")
        self._hero_bg = self.hero.create_image(0, 0, anchor="nw")
        self.hero.create_text(26, 33, text="agentlog", anchor="w", fill=theme.TEXT,
                              font=("Segoe UI", 25, "bold"))
        self.hero.create_text(28, 72, text="对话归档  /  留住每一次有价值的交流",
                              anchor="w", fill=theme.SUB, font=theme.FONT)
        self._hero_count = self.hero.create_text(900, 40, text="", anchor="e",
                                                 fill=theme.ACCENT, font=theme.FONT)
        self.hero.bind("<Configure>", lambda e: self.hero.coords(
            self._hero_count, e.width - 28, 40))

        top = self._card(fill="x", padx=24).inner
        status = ttk.Frame(top)
        status.pack(fill="x", pady=(2, 8))
        self.status_var = tk.StringVar(value="正在检测守护状态…")
        self.status_label = ttk.Label(status, textvariable=self.status_var,
                                      font=("Microsoft YaHei", 10, "bold"))
        self.status_label.pack(side="left")
        ttk.Button(status, text="外观设置", command=self.pick_background).pack(side="right")
        controls = ttk.Frame(top)
        controls.pack(fill="x", pady=(0, 2))
        self.start_button = ttk.Button(controls, text="启动守护", command=self.do_start)
        self.stop_button = ttk.Button(controls, text="停止", command=self.do_stop)
        self.restart_button = ttk.Button(controls, text="重启", command=self.do_restart)
        for button in (self.start_button, self.stop_button, self.restart_button):
            button.pack(side="left", padx=(0, 6))
        self.scan_button = ttk.Button(controls, text="立即扫描", style="Accent.TButton",
                                       command=self.do_scan)
        self.scan_button.pack(side="left", padx=(12, 0))
        self.auto_var = tk.BooleanVar(value=self._autostart_on())
        self.auto_chk = ttk.Checkbutton(controls, text="开机自启", variable=self.auto_var,
                                         command=self.toggle_autostart)
        self.auto_chk.pack(side="right")

        bottom = self._card(side="bottom", fill="x", padx=24, pady=(12, 20)).inner
        body = self._card(fill="both", expand=True, padx=24, pady=(12, 0)).inner
        title_row = ttk.Frame(body)
        title_row.pack(fill="x", padx=10, pady=(6, 10))
        ttk.Label(title_row, text="对话资料库", style="Title.TLabel").pack(side="left")
        ttk.Label(title_row, text="双击打开文件  ·  F5 刷新  ·  Ctrl+F 搜索",
                  style="Sub.TLabel").pack(side="right")
        self.notebook = ttk.Notebook(body)
        self.notebook.pack(fill="both", expand=True)
        file_tab = ttk.Frame(self.notebook)
        session_tab = ttk.Frame(self.notebook)
        self.notebook.add(file_tab, text="  文件列表  ")
        self.notebook.add(session_tab, text="  会话列表  ")
        from .daily_classic import ClassicDailyView
        self.daily_page = ClassicDailyView(self.notebook)
        self.notebook.add(self.daily_page, text="  每日对话  ")

        options = ttk.Frame(file_tab, padding=(10, 10))
        options.pack(fill="x")
        ttk.Label(options, text="扫描输出").pack(side="left", padx=(0, 10))
        self.fmt_txt_var = tk.BooleanVar(value=False)
        self.fmt_md_var = tk.BooleanVar(value=True)
        self.fmt_json_var = tk.BooleanVar(value=False)
        for label, variable in (("TXT", self.fmt_txt_var), ("Markdown", self.fmt_md_var),
                                ("JSON", self.fmt_json_var)):
            ttk.Checkbutton(options, text=label, variable=variable,
                            command=self._on_format_change).pack(side="left", padx=(0, 12))
        self.thinking_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options, text="包含思考内容", variable=self.thinking_var,
                        command=self._on_thinking_change).pack(side="left", padx=8)
        ttk.Button(options, text="刷新文件", command=self.refresh_exports).pack(side="right")

        filters = ttk.Frame(file_tab, padding=(10, 0, 10, 10))
        filters.pack(fill="x")
        self.filter_var = tk.StringVar(value="全部")
        self.ffilter_var = tk.StringVar(value="全部")
        self.tfilter_var = tk.StringVar(value="全部")
        menus = []
        for label, variable, values, width in (
                ("Agent", self.filter_var, ["全部"], 10),
                ("格式", self.ffilter_var, ["全部", "txt", "md", "json"], 6),
                ("思考", self.tfilter_var, ["全部", "无思考", "有思考"], 7)):
            ttk.Label(filters, text=label).pack(side="left", padx=(0, 5))
            menu = ttk.Combobox(filters, textvariable=variable, values=values,
                                width=width, state="readonly")
            menu.pack(side="left", padx=(0, 12))
            menu.bind("<<ComboboxSelected>>", self._on_filter_change)
            menus.append(menu)
        self.filter_menu, self.ffilter_menu, self.tfilter_menu = menus
        ttk.Label(filters, text="搜索").pack(side="left", padx=(0, 5))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(filters, textvariable=self.search_var, width=12)
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_entry.bind("<Return>", lambda e: self.refresh_exports())
        self.search_var.trace_add("write", lambda *_: self._queue_search("files"))
        ttk.Button(filters, text="清理小会话", command=self.do_prune).pack(side="right", padx=(10, 0))

        selection = ttk.Frame(file_tab, padding=(10, 10))
        selection.pack(side="bottom", fill="x")
        self.select_all_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(selection, text="全选", variable=self.select_all_var,
                        command=self._toggle_select_all).pack(side="left")
        ttk.Button(selection, text="取消选择", command=self._deselect_all).pack(side="left", padx=8)
        ttk.Button(selection, text="删除选中", style="Danger.TButton",
                   command=self._delete_selected).pack(side="left")
        self.sel_count_var = tk.StringVar()
        ttk.Label(selection, textvariable=self.sel_count_var, style="Sub.TLabel").pack(side="left", padx=12)
        ttk.Button(selection, text="打开导出目录", command=self.open_dir).pack(side="right")

        file_body = ttk.Frame(file_tab, padding=(10, 0))
        file_body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(file_body, columns=("agent", "file", "msgs", "mtime"),
                                 displaycolumns=("agent", "msgs", "mtime"),
                                 show="tree headings", selectmode="extended", height=8)
        for col, label, width, minimum, stretch in (
                ("#0", "对话文件", 440, 250, True), ("agent", "Agent", 165, 130, False),
                ("file", "文件", 190, 100, True), ("msgs", "消息数", 75, 60, False),
                ("mtime", "更新时间 ↓", 165, 145, False)):
            self.tree.heading(col, text=label, command=lambda c=col: self._sort_tree(c))
            self.tree.column(col, width=width, minwidth=minimum, stretch=stretch)
        self._sort_col, self._sort_reverse = "mtime", True
        self._tree_scrollbars(file_body, self.tree)
        self.tree.bind("<Double-1>", self.open_selected)
        self.tree.bind("<Return>", self.open_selected)
        self.tree.bind("<<TreeviewSelect>>", self._on_select_change)
        self.file_empty = ttk.Label(file_body, text="还没有导出文件，点击「立即扫描」开始归档。",
                                     style="Sub.TLabel", justify="center")

        sess_filters = ttk.Frame(session_tab, padding=10)
        sess_filters.pack(fill="x")
        ttk.Label(sess_filters, text="Agent").pack(side="left", padx=(0, 5))
        self.sess_agent_var = tk.StringVar(value="全部")
        self.sess_agent_menu = ttk.Combobox(sess_filters, textvariable=self.sess_agent_var,
                                           values=["全部"], width=10, state="readonly")
        self.sess_agent_menu.pack(side="left", padx=(0, 16))
        self.sess_agent_menu.bind("<<ComboboxSelected>>", self._on_sess_filter_change)
        ttk.Label(sess_filters, text="搜索").pack(side="left", padx=(0, 5))
        self.sess_search_var = tk.StringVar()
        self.sess_search_entry = ttk.Entry(sess_filters, textvariable=self.sess_search_var, width=22)
        self.sess_search_entry.pack(side="left", fill="x", expand=True)
        self.sess_search_entry.bind("<Return>", lambda e: self._refresh_sessions())
        self.sess_search_var.trace_add("write", lambda *_: self._queue_search("sessions"))
        ttk.Button(sess_filters, text="刷新会话", command=lambda: self._refresh_sessions(force=True)).pack(
            side="right", padx=(10, 0))
        session_body = ttk.Frame(session_tab, padding=(10, 0, 10, 10))
        session_body.pack(fill="both", expand=True)
        cols = ("agent", "project", "title", "session_id", "start_time", "update_time", "msg_count")
        self.session_tree = ttk.Treeview(session_body, columns=cols, show="headings", height=8)
        for col, label, width in zip(cols,
                ("Agent", "项目路径", "标题", "Session ID", "开始时间", "最后更新 ↓", "消息数"),
                (165, 180, 220, 100, 160, 160, 75)):
            self.session_tree.heading(col, text=label, command=lambda c=col: self._sort_session_tree(c))
            self.session_tree.column(col, width=width, minwidth=width, stretch=col in ("project", "title"))
        self._sess_sort_col, self._sess_sort_reverse = "update_time", True
        self._tree_scrollbars(session_body, self.session_tree)
        self.session_tree.bind("<Double-1>", self._open_session_file)
        self.session_tree.bind("<Return>", self._open_session_file)
        self.session_empty = ttk.Label(session_body, text="暂无匹配的会话，试试其他 Agent 或搜索词。",
                                        style="Sub.TLabel", justify="center")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        ttk.Button(bottom, text="最小化到托盘", command=self.minimize).pack(side="left")
        ttk.Button(bottom, text="运行日志", command=self.show_logs).pack(side="left", padx=8)
        ttk.Button(bottom, text="退出", command=self.quit_app).pack(side="right")
        self.hint = tk.StringVar(value="就绪，归档保存在本地。")
        ttk.Label(bottom, textvariable=self.hint, style="Sub.TLabel", wraplength=590).pack(
            side="left", padx=16)

    @staticmethod
    def _tree_scrollbars(frame, tree):
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tree.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)

    def _focus_search(self, event=None):
        if self.notebook.index("current") == 2:
            self.daily_page.entry.focus_set()
            return "break"
        entry = self.search_entry if self.notebook.index("current") == 0 else self.sess_search_entry
        entry.focus_set()
        entry.selection_range(0, "end")
        return "break"

    def _queue_search(self, kind):
        job = self._search_jobs.get(kind)
        if job:
            self.root.after_cancel(job)
        def run():
            self._search_jobs.pop(kind, None)
            (self.refresh_exports if kind == "files" else self._refresh_sessions)()
        self._search_jobs[kind] = self.root.after(250, run)

    def _on_tab_changed(self, event=None):
        if self.notebook.index("current") == 1:
            self._refresh_sessions()
        elif self.notebook.index("current") == 2:
            self.daily_page.reload()

    def refresh_all(self):
        if self.notebook.index("current") == 2:
            self.daily_page.reload()
        self.refresh_exports()
        self._refresh_sessions(force=True)
        self.refresh_status()

    # ---- status ----
    def refresh_status(self):
        pid = core.read_pid()
        running = core.is_running(pid)
        if running:
            # Routed agents fail when the in-daemon proxy is down, so show
            # its health next to the daemon status.
            proxy = "proxy ✓" if core.proxy_alive() else "proxy ✗ (路由的 agent 将无法连接)"
            self.status_var.set(f"状态: 运行中 (pid {pid}) · {proxy}")
        else:
            self.status_var.set("状态: 已停止")
        self._running = running
        self.status_label.configure(foreground=theme.ACCENT if running else theme.SUB)
        self.start_button.state(["disabled"] if running else ["!disabled"])
        for button in (self.stop_button, self.restart_button):
            button.state(["!disabled"] if running else ["disabled"])

    def _tick(self):
        self.refresh_status()
        self._timer = self.root.after(3000, self._tick)

    # ---- actions ----
    def do_start(self):
        core.cmd_start()
        self.refresh_status()

    def do_stop(self):
        core.cmd_stop()
        self.refresh_status()

    def do_restart(self):
        core.cmd_stop()
        self.refresh_status()
        core.cmd_start()
        self.refresh_status()

    def _prune_settings_dialog(self):
        """Ask for the prune thresholds (message count / age in hours).
        Returns (min_messages, hours) or None when cancelled. Defaults mirror
        config.MIN_MESSAGES / config.PRUNE_AFTER_HOURS."""
        result = {}

        win = tk.Toplevel(self.root)
        win.title("清理小会话 - 参数")
        win.transient(self.root)
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=14)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="消息数阈值 n:").grid(row=0, column=0,
                                                  sticky="w", pady=4)
        n_var = tk.IntVar(value=config.MIN_MESSAGES)
        n_spin = ttk.Spinbox(frm, from_=0, to=100000, textvariable=n_var,
                             width=8)
        n_spin.grid(row=0, column=1, sticky="w", padx=(8, 20))

        ttk.Label(frm, text="对话静置时间(小时):").grid(row=1, column=0,
                                                         sticky="w", pady=4)
        h_var = tk.DoubleVar(value=float(config.PRUNE_AFTER_HOURS))
        h_spin = ttk.Spinbox(frm, from_=0, to=100000, increment=1,
                             textvariable=h_var, width=8)
        h_spin.grid(row=1, column=1, sticky="w", padx=(8, 20))

        ttk.Label(frm, foreground=theme.SUB,
                  text="清理: 消息数 ≤ n 且最后一条消息早于设定小时数\n"
                       "(源数据不会被改动,仅删导出文件且不会重新生成)"
                  ).grid(row=2, column=0, columnspan=2, sticky="w",
                         pady=(8, 0))

        def ok():
            try:
                n = int(n_var.get())
                h = float(h_var.get())
            except (tk.TclError, ValueError):
                messagebox.showerror("参数错误", "请输入有效数字。", parent=win)
                return
            if n < 0 or h < 0:
                messagebox.showerror("参数错误", "数值不能为负。", parent=win)
                return
            result["r"] = (n, h)
            win.destroy()

        btns = ttk.Frame(frm)
        btns.grid(row=3, column=0, columnspan=2, pady=(12, 0))
        ttk.Button(btns, text="确定", command=ok).pack(side="left", padx=6)
        ttk.Button(btns, text="取消", command=win.destroy).pack(side="left",
                                                                 padx=6)
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        win.bind("<Return>", lambda e: ok())
        n_spin.focus_set()
        win.update_idletasks()
        win.geometry(f"+{self.root.winfo_rootx() + 120}+"
                     f"{self.root.winfo_rooty() + 120}")
        win.grab_set()  # modal
        self.root.wait_window(win)
        return result.get("r")

    def do_prune(self):
        """Manual prune of tiny stale conversation exports: ask for the
        thresholds first, confirm the collected files, then delete."""
        try:
            thresholds = self._prune_settings_dialog()
            if thresholds is None:
                return
            min_messages, hours = thresholds
            state = core.load_state()
            details = {}
            targets = core.prune_exports(state, min_messages=min_messages,
                                         hours=hours, dry_run=True, details=details)
            if not targets:
                text = core.format_prune_feedback(details, preview=True)
                self.hint.set(text)
                messagebox.showinfo("清理结果", text, parent=self.root)
                return
            names = "\n".join("  " + os.path.basename(f) for f in targets[:8])
            more = f"\n  ...等共 {len(targets)} 个文件" if len(targets) > 8 else ""
            if not messagebox.askyesno(
                    "确认清理",
                    core.format_prune_feedback(details, preview=True) + "\n\n" + f"将删除 {len(targets)} 个小会话导出文件"
                    f"(消息数 ≤ {min_messages} 且超过 {hours:g} 小时):\n"
                    f"{names}{more}\n\n删除后不会自动重新生成。确定?"):
                return
            core.prune_and_save(min_messages=min_messages, hours=hours,
                                details=details, approved_files=targets)
            text = core.format_prune_feedback(details)
            self.hint.set(text)
            (messagebox.showwarning if details.get("errors") else messagebox.showinfo)("清理结果", text, parent=self.root)
        except Exception as e:
            self.hint.set(f"清理出错: {e}")
        self.refresh_exports()

    def do_scan(self):
        try:
            # Apply current settings before scanning
            new_thinking = self.thinking_var.get()
            # Build format list from checkboxes
            formats = []
            if self.fmt_txt_var.get():
                formats.append("txt")
            if self.fmt_md_var.get():
                formats.append("md")
            if self.fmt_json_var.get():
                formats.append("json")
            if not formats:
                formats = ["md"]  # default
            
            # Check if settings changed - if so, clear state to force regeneration
            settings_changed = (new_thinking != core.config.INCLUDE_THINKING or
                                formats != core.OUTPUT_FORMATS)

            core.config.set_options(include_thinking=new_thinking,
                                    formats=formats)
            
            core.scan_and_save(reset=settings_changed)
            self._session_cache = None
            if self.notebook.index("current") == 1:
                self._refresh_sessions(force=True)
            self.hint.set(f"已扫描 (格式: {','.join(formats)}, "
                         f"思考: {'是' if core.config.INCLUDE_THINKING else '否'})。")
        except Exception as e:
            self.hint.set(f"扫描出错: {e}")
        self.refresh_exports()

    def show_logs(self):
        from ..diagnostics import read_log_tail
        win = tk.Toplevel(self.root)
        win.title("运行日志")
        win.geometry("900x580")
        ttk.Label(win, text=config.LOG_FILE).pack(anchor="w", padx=12, pady=8)
        preview = tk.Text(win, wrap="none", state="disabled")
        preview.pack(fill="both", expand=True, padx=12)
        def refresh():
            try:
                text = read_log_tail(300) or "暂无运行日志。"
            except OSError as exc:
                text = str(exc)
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("1.0", text)
            preview.configure(state="disabled")
            preview.see("end")
        ttk.Button(win, text="刷新", command=refresh).pack(pady=8)
        refresh()

    def toggle_autostart(self):
        if self.auto_var.get():
            core.cmd_install()
            self.hint.set("已启用开机自启 (Startup 快捷方式)。")
        else:
            core.cmd_uninstall()
            self.hint.set("已取消开机自启。")
        self.auto_var.set(self._autostart_on())

    def _autostart_on(self):
        try:
            if os.name != "nt":
                return bool(core.linux_autostart())
            if not os.path.exists(core.startup_lnk_path()):
                return False
            # The lnk alone is not enough: Windows skips it at logon when the
            # StartupApproved flag marks it disabled (Task Manager / OEM
            # startup managers can set that behind our back).
            return not core.autostart_blocked()
        except Exception:
            return False

    # ---- settings callbacks ----
    def _on_format_change(self):
        formats = []
        if self.fmt_txt_var.get():
            formats.append("txt")
        if self.fmt_md_var.get():
            formats.append("md")
        if self.fmt_json_var.get():
            formats.append("json")
        self.hint.set(f"输出格式: {','.join(formats) if formats else '无'}")

    def _on_thinking_change(self):
        val = "包含" if self.thinking_var.get() else "不包含"
        self.hint.set(f"思考内容: {val}")

    def _on_filter_change(self, event=None):
        self.select_all_var.set(False)
        self.refresh_exports()

    def _on_sess_filter_change(self, event=None):
        """Refresh session list when filter changes."""
        self._refresh_sessions()

    def _sort_session_tree(self, col):
        """Sort session treeview by column header click."""
        if self._sess_sort_col == col:
            self._sess_sort_reverse = not self._sess_sort_reverse
        else:
            self._sess_sort_col = col
            self._sess_sort_reverse = False
        
        # Update heading arrows
        for c in ("agent", "project", "title", "session_id", "start_time",
                  "update_time", "msg_count"):
            text = self.session_tree.heading(c)["text"].rstrip(" ↓↑")
            if c == col:
                text += " ↑" if not self._sess_sort_reverse else " ↓"
            self.session_tree.heading(c, text=text)
        self._apply_session_sort()

    def _apply_session_sort(self):
        col = self._sess_sort_col
        # Get all items with their values
        items = []
        for item in self.session_tree.get_children():
            tags = self.session_tree.item(item, "tags")
            vals = self.session_tree.item(item, "values")
            idx = {"agent": 0, "project": 1, "title": 2, "session_id": 3,
                   "start_time": 4, "update_time": 5, "msg_count": 6}.get(col, 0)
            val = vals[idx] if idx < len(vals) else ""
            # msg_count is numeric - sort numerically, not as text
            # ("10" must not sort before "9").
            if col == "msg_count":
                val = int(val) if str(val).isdigit() else -1
            items.append((val, item, tags))
        
        # Sort items
        items.sort(key=lambda x: x[0], reverse=self._sess_sort_reverse)
        
        # Reinsert in sorted order
        for idx, (val, item, tags) in enumerate(items):
            self.session_tree.move(item, "", idx)

    def _sort_tree(self, col):
        """Sort treeview by column header click."""
        if self._sort_col == col:
            self._sort_reverse = not self._sort_reverse
        else:
            self._sort_col = col
            self._sort_reverse = False
        
        # Update heading arrows
        for c in ("#0", "agent", "file", "msgs", "mtime"):
            text = self.tree.heading(c)["text"].rstrip(" ↓↑")
            if c == col:
                text += " ↑" if not self._sort_reverse else " ↓"
            self.tree.heading(c, text=text)
        self._apply_tree_sort()

    def _apply_tree_sort(self):
        """Reorder the file tree by the current _sort_col/_sort_reverse
        (without toggling). Called after every refresh so the list is
        displayed sorted by default."""
        col = self._sort_col
        # Get all items with their values
        items = []
        for item in self.tree.get_children():
            tags = self.tree.item(item, "tags")
            if col == "#0":
                val = self.tree.item(item, "text")
            else:
                idx = {"agent": 0, "file": 1, "msgs": 2, "mtime": 3}.get(col, 0)
                vals = self.tree.item(item, "values")
                val = vals[idx] if idx < len(vals) else ""
                # msg count is numeric - sort numerically, not as text
                if col == "msgs":
                    val = int(val) if str(val).isdigit() else -1
            items.append((val, item, tags))
        
        # Sort items
        items.sort(key=lambda x: x[0], reverse=self._sort_reverse)
        
        # Reinsert in sorted order
        for idx, (val, item, tags) in enumerate(items):
            self.tree.move(item, "", idx)

    # ---- selection ----
    def _toggle_select_all(self):
        if self.select_all_var.get():
            children = self.tree.get_children()
            self.tree.selection_set(children)
        else:
            self.tree.selection_remove(*self.tree.get_children())
        self._update_sel_count()

    def _deselect_all(self):
        self.select_all_var.set(False)
        self.tree.selection_remove(*self.tree.get_children())
        self._update_sel_count()

    def _on_select_change(self, event=None):
        self._update_sel_count()

    def _update_sel_count(self):
        n = len(self.tree.selection())
        total = len(self.tree.get_children())
        self.select_all_var.set(total > 0 and n == total)
        if n == 0:
            self.sel_count_var.set(f"共 {total} 项")
        else:
            self.sel_count_var.set(f"已选 {n}/{total} 项")

    def _delete_selected(self):
        selected = self.tree.selection()
        if not selected:
            self.hint.set("未选中任何文件。")
            return
        files = []
        for item in selected:
            full = self.tree.item(item, "tags")[0]
            if full:
                files.append(full)
        if not files:
            return
        count = len(files)
        if not messagebox.askyesno("确认删除",
                                   f"确定要删除选中的 {count} 个文件吗？\n此操作不可撤销。"):
            return
        deleted = 0
        for fp in files:
            try:
                os.remove(fp)
                deleted += 1
            except OSError as e:
                self.hint.set(f"删除失败: {e}")
        # Clean up empty _thinking folders
        for agent_dir in os.listdir(OUTPUT_ROOT):
            think_dir = os.path.join(OUTPUT_ROOT, agent_dir, core.THINKING_DIR)
            if os.path.isdir(think_dir) and not os.listdir(think_dir):
                try:
                    os.rmdir(think_dir)
                except OSError:
                    pass
        self.hint.set(f"已删除 {deleted} 个文件。")
        self.refresh_exports()

    # ---- exports ----
    _MSG_COUNT_RE = None  # compiled lazily (class-level cache)

    def _read_msg_count(self, full, fn, mtime):
        """Message count shown in the file list, taken from the export
        header ("# Messages: N" / "- **Messages:** N"); JSON exports are
        parsed. Cached per (path, mtime) so refreshes stay cheap."""
        cache = getattr(self, "_msg_count_cache", None)
        if cache is None:
            cache = self._msg_count_cache = {}
        ck = (full, mtime)
        if ck in cache:
            return cache[ck]
        n = "?"
        try:
            if fn.endswith(".json"):
                import json
                with open(full, encoding="utf-8") as fh:
                    data = json.load(fh)
                n = len(data.get("messages") or []) if isinstance(data, dict) else "?"
            else:
                if AgentLogGUI._MSG_COUNT_RE is None:
                    import re
                    AgentLogGUI._MSG_COUNT_RE = re.compile(r"Messages:\**\s*(\d+)")
                with open(full, encoding="utf-8") as fh:
                    for _ in range(12):
                        line = fh.readline()
                        if not line:
                            break
                        m = AgentLogGUI._MSG_COUNT_RE.search(line)
                        if m:
                            n = int(m.group(1))
                            break
        except (OSError, ValueError):
            pass
        cache[ck] = n
        return n

    def refresh_exports(self):
        selected_paths = {self.tree.item(item, "tags")[0] for item in self.tree.selection()}
        scroll = self.tree.yview()
        for item in self.tree.get_children():
            self.tree.delete(item)
        if not os.path.isdir(OUTPUT_ROOT):
            self._update_sel_count()
            self.file_empty.place(relx=.5, rely=.5, anchor="center")
            self.hero.itemconfigure(self._hero_count, text="等待首次归档")
            return

        # Collect all agents and items
        agents_set = set()
        all_items = []
        for agent in sorted(os.listdir(OUTPUT_ROOT)):
            adir = os.path.join(OUTPUT_ROOT, agent)
            if not os.path.isdir(adir):
                continue
            agents_set.add(agent)

            # Normal files (no thinking) - support txt, md, json
            for fn in sorted(os.listdir(adir)):
                if not fn.endswith((".txt", ".md", ".json")):
                    continue
                full = os.path.join(adir, fn)
                if os.path.isfile(full):
                    try:
                        mtime = os.stat(full).st_mtime_ns
                    except OSError:
                        continue
                    all_items.append((agent, fn, full, False, mtime))

            # Thinking files (in _thinking subfolder)
            think_dir = os.path.join(adir, core.THINKING_DIR)
            if os.path.isdir(think_dir):
                for fn in sorted(os.listdir(think_dir)):
                    if not fn.endswith((".txt", ".md", ".json")):
                        continue
                    full = os.path.join(think_dir, fn)
                    if os.path.isfile(full):
                        try:
                            mtime = os.stat(full).st_mtime_ns
                        except OSError:
                            continue
                        all_items.append((agent, fn, full, True, mtime))

        # Update agent filter dropdown
        agent_list = ["全部"] + sorted(agents_set)
        current_agent = self.filter_var.get()
        self.filter_menu["values"] = agent_list
        if current_agent not in agent_list:
            self.filter_var.set("全部")

        # Get filter values
        sel_agent = self.filter_var.get()
        sel_fmt = self.ffilter_var.get()
        sel_think = self.tfilter_var.get()
        search_key = self.search_var.get().strip().lower()

        # Apply filters
        for agent, fn, full, has_thinking, mtime in all_items:
            display_agent = (export_client(full) or agent) if agent == "codex" else agent
            # Agent filter
            if sel_agent != "全部" and agent != sel_agent:
                continue

            # Format filter
            if sel_fmt != "全部":
                if not fn.endswith(f".{sel_fmt}"):
                    continue

            # Thinking filter
            if sel_think == "无思考" and has_thinking:
                continue
            if sel_think == "有思考" and not has_thinking:
                continue

            # Search filter
            if search_key:
                if search_key not in fn.lower() and search_key not in display_agent.lower():
                    continue

            # Display name with thinking marker
            display_fn = fn
            if has_thinking:
                display_fn = f"{fn} (有思考)"

            # Format mtime
            from datetime import datetime
            mtime_str = datetime.fromtimestamp(mtime / 1e9).strftime("%Y-%m-%d %H:%M")

            # Message count from the export header (cheap: head lines only;
            # json exports have no header count, count via parse)
            nmsgs = self._read_msg_count(full, fn, mtime)

            item = self.tree.insert("", "end", text=display_fn,
                                    values=(display_agent, fn, nmsgs, mtime_str), tags=(full,))
            if full in selected_paths:
                self.tree.selection_add(item)

        # Apply current sort (default: mtime descending)
        self._apply_tree_sort()
        if scroll:
            self.tree.yview_moveto(scroll[0])
        self._update_sel_count()
        if self.tree.get_children():
            self.file_empty.place_forget()
        else:
            self.file_empty.configure(text="没有匹配的文件，试试其他筛选条件或搜索词。")
            self.file_empty.place(relx=.5, rely=.5, anchor="center")
        self.hero.itemconfigure(self._hero_count,
                               text=f"{len(all_items)} 份归档  /  {len(agents_set)} 个 Agent")
        live_keys = {(full, mtime) for _, _, full, _, mtime in all_items}
        self._msg_count_cache = {key: value for key, value in
                                 getattr(self, "_msg_count_cache", {}).items() if key in live_keys}

    def _refresh_sessions(self, force=False):
        """Refresh the session list (data layer: agentlog.gui.sessions)."""
        if force or self._session_cache is None:
            self._load_sessions_async()
            if self._session_cache is None:
                self.session_empty.configure(text="正在读取会话，您可以继续操作其他功能…")
                self.session_empty.place(relx=.5, rely=.5, anchor="center")
                return
        for item in self.session_tree.get_children():
            self.session_tree.delete(item)

        sel_agent = self.sess_agent_var.get() if hasattr(self, "sess_agent_var") else "全部"
        search_key = (self.sess_search_var.get().strip().lower()
                      if hasattr(self, "sess_search_var") else "")

        all_sessions, agents = self._session_cache

        agent_list = ["全部"] + agents
        if hasattr(self, "sess_agent_menu"):
            current_agent = self.sess_agent_var.get()
            self.sess_agent_menu["values"] = agent_list
            if current_agent not in agent_list:
                self.sess_agent_var.set("全部")
                sel_agent = "全部"

        sessions = [row for row in all_sessions
                    if (sel_agent == "全部" or row[0] == sel_agent)
                    and (not search_key or any(search_key in str(row[i]).lower()
                                               for i in (0, 1, 2, 3, 7))
                         or search_key in getattr(row, "agent_label", row[0]).lower())]

        for row in sessions:
            (agent, project, conv_title, sid_short, start_time, update_time,
             msg_count, full_sid, directory) = row
            self.session_tree.insert(
                "", "end",
                values=(getattr(row, "agent_label", agent), project, conv_title or "", sid_short,
                        start_time, update_time, msg_count),
                tags=(full_sid, directory, conv_title or "", agent, getattr(row, "archive_stem", "")))
        self._apply_session_sort()
        if sessions:
            self.session_empty.place_forget()
        else:
            self.session_empty.configure(text="暂无匹配的会话，试试其他 Agent 或搜索词。")
            self.session_empty.place(relx=.5, rely=.5, anchor="center")

    def _load_sessions_async(self):
        """Keep SQLite / transcript parsing off the Tk event loop."""
        if self._session_loading:
            return
        self._session_loading = True
        results = queue.SimpleQueue()

        def work():
            try:
                results.put((collect_sessions(), None))
            except Exception as exc:
                results.put((None, str(exc)))

        def poll():
            self._session_job = None
            try:
                result, error = results.get_nowait()
            except queue.Empty:
                self._session_job = self.root.after(80, poll)
                return
            self._session_loading = False
            if error is not None:
                self.hint.set(f"读取会话失败: {error}")
                self.session_empty.configure(text="读取会话失败，请点击「刷新会话」重试。")
                return
            self._session_cache = result
            self._refresh_sessions()

        threading.Thread(target=work, name="agentlog-session-list", daemon=True).start()
        self._session_job = self.root.after(80, poll)


    def open_selected(self, event):
        sel = self.tree.selection()
        if not sel:
            return
        item = sel[0]
        full = self.tree.item(item, "tags")[0]
        if not full or not os.path.exists(full):
            return
        try:
            os.startfile(full)
        except Exception as e:
            messagebox.showerror("打开失败", str(e))

    def _open_session_file(self, event):
        """Open the exported file for the selected session."""
        sel = self.session_tree.selection()
        if not sel:
            return
        item = sel[0]
        values = self.session_tree.item(item, "values")
        tags = self.session_tree.item(item, "tags")
        if not values or not tags:
            return

        agent = tags[3] if len(tags) > 3 else values[0]  # storage family, not display label
        sid, cwd, conv_title = tags[0], tags[1], (tags[2] if len(tags) > 2 else "")
        if not cwd:
            return

        if not os.path.isdir(OUTPUT_ROOT):
            return

        # Remove ses_ prefix if present
        sid_clean = sid[4:] if sid.startswith("ses_") else sid
        sid_short = sid_clean[:8] if len(sid_clean) > 8 else sid_clean

        # Export filenames follow write_export(): one merged file per
        # conversation group named path_tail(cwd) + "-" + title; legacy
        # layouts (per-session / untitled merge) are tried as fallbacks.
        tail = core.path_tail(cwd)
        archive_stem = tags[4] if len(tags) > 4 else ""
        if archive_stem:
            wanted_stems = {archive_stem}
        else:
            wanted_stems = {tail, tail + "-" + sid_short}
            if conv_title:
                wanted_stems.add(f"{tail}-{conv_title}")

        # Search for matching file in the agent directory
        agent_dir = os.path.join(OUTPUT_ROOT, agent)
        if not os.path.isdir(agent_dir):
            # Try case-insensitive search
            for d in os.listdir(OUTPUT_ROOT):
                if d.lower() == agent.lower():
                    agent_dir = os.path.join(OUTPUT_ROOT, d)
                    break

        if not os.path.isdir(agent_dir):
            messagebox.showinfo("提示", f"未找到 agent '{agent}' 的导出目录")
            return

        # Check both regular and thinking directories
        for subdir in ("", core.THINKING_DIR):
            check_dir = os.path.join(agent_dir, subdir) if subdir else agent_dir
            if not os.path.isdir(check_dir):
                continue

            for fn in sorted(os.listdir(check_dir)):
                stem, dot, ext = fn.rpartition(".")
                if dot and ext in ("txt", "md", "json") and stem in wanted_stems:
                    full_path = os.path.join(check_dir, fn)
                    try:
                        os.startfile(full_path)
                    except Exception as e:
                        messagebox.showerror("打开失败", str(e))
                    return

        messagebox.showinfo("提示", f"未找到 session {sid_short} 的导出文件")

    def open_dir(self):
        try:
            os.startfile(OUTPUT_ROOT)
        except Exception as e:
            messagebox.showerror("打开失败", str(e))

    # ---- window / tray ----
    def minimize(self):
        self._ensure_tray()
        if self.tray_teardown is None:
            # No tray available (non-Windows or creation failed): fall back to
            # a normal minimize so the window stays reachable from the
            # taskbar instead of being withdrawn forever.
            self.root.iconify()
            return
        self.root.withdraw()

    def _ensure_tray(self):
        if self.tray_teardown is not None:
            return
        try:
            self.tray_teardown = build_tray(
                notify={}, restore=self.restore, quit_app=self.quit_app,
                output_root=OUTPUT_ROOT, icon_path=ICON_PATH,
                on_start=core.cmd_start, on_stop=core.cmd_stop)
        except Exception as e:
            self.hint.set(f"托盘初始化失败: {e}")

    def restore(self):
        self.root.deiconify()
        self.root.lift()
        self.root.after(0, self.refresh_status)

    def on_close(self):
        # minimize to tray instead of exiting
        self.minimize()

    def quit_app(self):
        for job in list(self._search_jobs.values()) + [self._wp_job, self._session_job]:
            if job:
                self.root.after_cancel(job)
        if self.tray_teardown:
            try:
                self.tray_teardown()
            except Exception:
                pass
            self.tray_teardown = None
        if self._timer:
            try:
                self.root.after_cancel(self._timer)
            except Exception:
                pass
        self.root.destroy()


def main():
    core._detach_streams()
    
    # Single instance check using named mutex (Windows) or PID file
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool,
                                              ctypes.c_wchar_p]
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            mutex = kernel32.CreateMutexW(None, False,
                                          "Local\\agentlog.gui.single.instance")
            if mutex and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                kernel32.CloseHandle(mutex)
                # Try to find and activate the existing window (the title
                # depends on the interface language, try both)
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                for title in ("agentlog - 对话记录守护",
                              "agentlog - Conversation Guard",
                              "agentlog"):
                    hwnd = user32.FindWindowW(None, title)
                    if hwnd:
                        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        user32.SetForegroundWindow(hwnd)
                        break
                sys.exit(0)
            # Keep handle alive for process lifetime
            globals()['_gui_mutex_handle'] = mutex
        except Exception:
            pass
    else:
        # Non-Windows: use a simple PID file check
        gui_pid_file = os.path.join(core.HERE, "agentlog_gui.pid")
        if os.path.exists(gui_pid_file):
            try:
                with open(gui_pid_file, encoding="utf-8") as f:
                    old_pid = int(f.read().strip())
                if core.is_running(old_pid):
                    print("agentlog GUI is already running.")
                    sys.exit(0)
            except (OSError, ValueError):
                pass
        try:
            with open(gui_pid_file, "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
        except OSError:
            pass

    # Prefer the product desktop when its optional toolkit is available.
    # The standard-library UI remains usable on minimal Python installs.
    if "--classic" not in sys.argv:
        import importlib.util
        if importlib.util.find_spec("PyQt6") is not None:
            from .qt_app import run_desktop
            return run_desktop()

    root = tk.Tk()
    app = AgentLogGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
