"""Standard-library daily explorer for installations without Qt."""
import queue
import os
import sys
import subprocess
import threading
import tkinter as tk
from datetime import date, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from ..daily import archive_paths, collect_day, export_day, render_day, today
from . import theme


class ClassicDailyView(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.report = None
        self.items = {}
        self.results = queue.Queue()
        self.generation = 0
        self.poll_id = None
        self.selection_key = None
        bar = ttk.Frame(self, padding=10)
        bar.pack(fill="x")
        self.day = tk.StringVar(value=today())
        ttk.Button(bar, text="前一天", command=lambda: self.move(-1)).pack(side="left")
        self.entry = ttk.Entry(bar, textvariable=self.day, width=13)
        self.entry.pack(side="left", padx=6)
        self.entry.bind("<Return>", lambda _: self.reload())
        ttk.Button(bar, text="后一天", command=lambda: self.move(1)).pack(side="left")
        ttk.Button(bar, text="今天", command=self.show_today).pack(side="left", padx=6)
        ttk.Button(bar, text="查看 / 刷新", command=self.reload).pack(side="left")
        ttk.Button(bar, text="导出选中项", command=lambda: self.export(True)).pack(side="right")
        ttk.Button(bar, text="导出全天", command=lambda: self.export(False)).pack(side="right", padx=6)
        self.summary = tk.StringVar(value="选择日期，按北京时间查看当天的实际问答。")
        ttk.Label(self, textvariable=self.summary, wraplength=900).pack(anchor="w", padx=12, pady=6)
        actions = ttk.Frame(self, padding=(10, 0, 10, 5))
        actions.pack(fill="x")
        ttk.Button(actions, text="打开完整记录", command=self.open_record).pack(side="left")
        ttk.Button(actions, text="原始记录", command=self.open_raw).pack(side="left", padx=6)
        ttk.Label(actions, text="会话日期").pack(side="left", padx=6)
        self.dates = ttk.Combobox(actions, state="readonly", width=13)
        self.dates.pack(side="left")
        self.dates.bind("<<ComboboxSelected>>", lambda _: self.jump_date())
        self.segment = tk.StringVar()
        ttk.Label(actions, textvariable=self.segment).pack(side="left", padx=10)
        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=8)
        left = ttk.Frame(body)
        self.tree = ttk.Treeview(left, columns=("messages",), show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="Agent / 对话")
        self.tree.heading("messages", text="消息")
        self.tree.column("#0", width=280)
        self.tree.column("messages", width=55, stretch=False)
        scroll = ttk.Scrollbar(left, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        right = ttk.Frame(body)
        self.preview = tk.Text(right, wrap="word", state="disabled", bg=theme.CONTENT,
                               fg=theme.TEXT, insertbackground=theme.TEXT, relief="flat", padx=14, pady=12)
        scroll = ttk.Scrollbar(right, command=self.preview.yview)
        self.preview.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.preview.pack(fill="both", expand=True)
        body.add(left, weight=1)
        body.add(right, weight=2)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.show_selection())
        self.tree.bind("<Double-1>", lambda _: self.open_record())

    def set_preview(self, text):
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")

    def move(self, step):
        try:
            value = date.fromisoformat(self.day.get()) + timedelta(days=step)
        except ValueError:
            messagebox.showwarning("日期格式", "请输入 YYYY-MM-DD。", parent=self)
            return
        self.day.set(value.isoformat())
        self.reload()

    def show_today(self):
        self.day.set(today())
        self.reload()

    def reload(self):
        day = self.day.get()
        try:
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError("date must be YYYY-MM-DD")
        except ValueError:
            messagebox.showwarning("日期格式", "请输入 YYYY-MM-DD。", parent=self)
            return
        self.generation += 1
        token = self.generation
        self.report = None
        self.tree.delete(*self.tree.get_children())
        self.set_preview("")
        self.summary.set("正在读取所选日期的对话…")
        def work():
            try:
                self.results.put((token, collect_day(day), None))
            except Exception as exc:
                self.results.put((token, None, str(exc)))
        threading.Thread(target=work, daemon=True).start()
        if self.poll_id is None:
            self.poll_id = self.after(100, self.poll)

    def poll(self):
        self.poll_id = None
        while not self.results.empty():
            token, report, error = self.results.get_nowait()
            if token != self.generation:
                continue
            if error:
                self.summary.set("读取失败：" + error)
                return
            if report.day != self.day.get():
                self.summary.set("日期已修改，请点击「查看 / 刷新」。")
                return
            self.report = report
            self.summary.set("%s · %d Agent · %d 段对话 · %d 次提问 · %d 条消息（北京时间）" % (
                report.day, len(report.agents), len(report.conversations), report.question_count, report.message_count))
            self.items.clear()
            selected = None
            for agent in report.agents:
                parent = self.tree.insert("", "end", text=agent, open=True)
                self.items[parent] = report.select(agent=agent)
                for c in report.conversations:
                    if c.agent == agent:
                        child = self.tree.insert(parent, "end", text=c.title, values=(len(c.messages),))
                        self.items[child] = report.select(conversation=c)
                        if (c.agent, c.cwd, c.session or c.title) == self.selection_key:
                            selected = child
            roots = self.tree.get_children()
            if roots:
                self.tree.selection_set(selected or roots[0])
                self.show_selection()
            else:
                self.set_preview("所选日期没有对话记录。")
            return
        self.poll_id = self.after(100, self.poll)

    def selected_report(self):
        selection = self.tree.selection()
        if self.report is None or not selection:
            return None
        return self.report.select_conversations(c for item in selection if item in self.items
                                                for c in self.items[item].conversations)

    def show_selection(self):
        report = self.selected_report()
        self.set_preview(render_day(report, "txt") if report else "")
        selected = self.tree.selection()
        if report and len(selected) == 1 and self.tree.parent(selected[0]):
            c = report.conversations[0]
            self.selection_key = c.agent, c.cwd, c.session or c.title
            self.dates["values"] = c.active_dates or (report.day,)
            self.dates.set(report.day)
            self.segment.set(("路由优先 + 本地补漏" if c.source.startswith("API proxy") else "本地日志")
                             + " · " + " - ".join(c.time_range))
        elif self.report is not None:
            self.selection_key = None
            self.dates["values"] = ()
            self.dates.set("")
            self.segment.set("")

    def jump_date(self):
        if self.dates.get():
            self.day.set(self.dates.get())
            self.reload()

    def open_record(self):
        report = self.selected_report()
        selected = self.tree.selection()
        if not report or len(selected) != 1 or not self.tree.parent(selected[0]):
            return
        paths = archive_paths(report.conversations[0])
        if paths:
            self.open_path(paths[0])
        else:
            self.open_raw()

    def open_raw(self):
        report = self.selected_report()
        selected = self.tree.selection()
        if not report or len(selected) != 1 or not self.tree.parent(selected[0]):
            return
        paths = [Path(p) for p in report.conversations[0].source_files if Path(p).is_file()]
        if not paths:
            messagebox.showinfo("原始记录", "源文件已不存在，请刷新后重试。", parent=self)
        elif len(paths) == 1:
            self.open_path(str(paths[0].parent if paths[0].suffix in (".db", ".sqlite") else paths[0]))
        else:
            menu = tk.Menu(self, tearoff=False)
            for p in paths:
                menu.add_command(label=p.name, command=lambda path=p: self.open_path(str(path)))
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    def open_path(self, path):
        try:
            if os.name == "nt":
                os.startfile(path)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])
        except OSError as exc:
            messagebox.showerror("无法打开", str(exc), parent=self)

    def export(self, selected):
        report = self.selected_report() if selected else self.report
        if report is None or not report.conversations:
            messagebox.showinfo("导出", "请先选择有记录的日期或对话。", parent=self)
            return
        path = filedialog.asksaveasfilename(parent=self, title="导出当天对话", defaultextension=".md",
                   initialfile="agentlog-" + report.day + ".md",
                   filetypes=[("Markdown", "*.md"), ("Text", "*.txt"), ("JSON", "*.json")])
        if not path:
            return
        try:
            export_day(report, path)
            self.summary.set("已导出：" + path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("导出失败", str(exc), parent=self)

    def destroy(self):
        if self.poll_id is not None:
            self.after_cancel(self.poll_id)
        super().destroy()
