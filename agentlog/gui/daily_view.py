"""Calendar-day explorer: agents -> conversations -> full daily messages."""
from PyQt6.QtCore import QDate, QItemSelection, QItemSelectionModel, QRect, Qt
from PyQt6.QtWidgets import (QComboBox, QDateEdit, QFileDialog, QHBoxLayout, QLabel,
                             QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                             QRubberBand, QSplitter, QTreeWidget, QTreeWidgetItem,
                             QTreeWidgetItemIterator, QVBoxLayout, QWidget, QApplication)

from ..daily import archive_paths, collect_day, export_day, ide_status, render_day, today
from .i18n import tr


class ConversationTree(QTreeWidget):
    """Native Ctrl/Shift selection plus a visible box dragged from empty space."""
    def __init__(self):
        super().__init__()
        self._box_origin = None
        self._box_base = []
        self._rubber_band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())
        self.setDragEnabled(False)

    def clear(self):
        self._box_origin = None
        self._box_base = []
        self._rubber_band.hide()
        super().clear()

    def mousePressEvent(self, event):
        if (self.selectionMode() == self.SelectionMode.ExtendedSelection
                and event.button() == Qt.MouseButton.LeftButton
                and not self.indexAt(event.position().toPoint()).isValid()):
            self._box_origin = event.position().toPoint()
            additive = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            self._box_base = list(self.selectionModel().selectedRows()) if additive else []
            if not additive:
                self.clearSelection()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._box_origin is not None:
            point = event.position().toPoint()
            if not self._rubber_band.isVisible() and (point - self._box_origin).manhattanLength() < QApplication.startDragDistance():
                return
            rect = QRect(self._box_origin, point).normalized()
            self._rubber_band.setGeometry(rect)
            self._rubber_band.show()
            selection = QItemSelection()
            for index in self._box_base:
                selection.select(index, index)
            iterator = QTreeWidgetItemIterator(self)
            while (item := iterator.value()) is not None:
                if rect.intersects(self.visualItemRect(item)):
                    index = self.indexFromItem(item)
                    selection.select(index, index)
                iterator += 1
            self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect
                                          | QItemSelectionModel.SelectionFlag.Rows)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._box_origin is not None and event.button() == Qt.MouseButton.LeftButton:
            self._box_origin = None
            self._box_base = []
            self._rubber_band.hide()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class DailyView(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.report = None
        self.loaded = False
        self._selected_key = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        controls = QHBoxLayout()
        self.date = QDateEdit(QDate.fromString(today(), "yyyy-MM-dd"))
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("yyyy-MM-dd")
        self.date.setAccessibleName(tr("选择日期"))
        for title, delta in ((tr("前一天"), -1), (tr("后一天"), 1)):
            btn = QPushButton(title)
            btn.clicked.connect(lambda checked=False, step=delta: self.date.setDate(self.date.date().addDays(step)))
            controls.addWidget(btn)
            if delta == -1:
                controls.addWidget(self.date)
        now = QPushButton(tr("今天"))
        now.clicked.connect(lambda: self.date.setDate(QDate.fromString(today(), "yyyy-MM-dd")))
        controls.addWidget(now)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜索当天的项目或对话内容…"))
        self.search.setClearButtonEnabled(True)
        controls.addWidget(self.search, 1)
        self.scope = QComboBox()
        self.scope.addItems([tr("导出全天"), tr("导出选中项")])
        controls.addWidget(self.scope)
        self.multi_select = QPushButton(tr("多选"))
        self.multi_select.setCheckable(True)
        self.multi_select.setToolTip(tr("在空白处拖框，Shift 连选，Ctrl 增减选择。"))
        self.multi_select.toggled.connect(self.set_multi_select)
        controls.addWidget(self.multi_select)
        self.export_button = QPushButton(tr("导出"))
        self.export_button.clicked.connect(self.export)
        self.export_button.setEnabled(False)
        controls.addWidget(self.export_button)
        layout.addLayout(controls)
        self.summary = QLabel(tr("按北京时间查看当天的实际消息。"))
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.sources = QLabel()
        self.sources.setWordWrap(True)
        self.sources.setObjectName("Muted")
        layout.addWidget(self.sources)
        self.selection_summary = QLabel()
        self.selection_summary.setWordWrap(True)
        self.selection_summary.setObjectName("Muted")
        layout.addWidget(self.selection_summary)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.tree = ConversationTree()
        self.tree.setHeaderLabels(["Agent / " + tr("对话"), tr("消息")])
        self.tree.setColumnWidth(0, 300)
        self.tree.setMinimumWidth(280)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        splitter.addWidget(self.tree)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText(tr("选择一个 Agent 或一段对话，查看当天的完整问答。"))
        right = QWidget()
        detail = QVBoxLayout(right)
        detail.setContentsMargins(0, 0, 0, 0)
        actions = QHBoxLayout()
        self.open_record_button = QPushButton(tr("打开完整记录"))
        self.open_record_button.clicked.connect(self.open_record)
        self.open_raw_button = QPushButton(tr("原始记录"))
        self.open_raw_button.clicked.connect(self.open_raw)
        self.open_record_button.setEnabled(False)
        self.open_raw_button.setEnabled(False)
        actions.addWidget(self.open_record_button)
        actions.addWidget(self.open_raw_button)
        actions.addStretch()
        actions.addWidget(QLabel(tr("会话日期")))
        self.conversation_dates = QComboBox()
        self.conversation_dates.setMinimumWidth(120)
        self.conversation_dates.setEnabled(False)
        self.conversation_dates.currentTextChanged.connect(self.jump_date)
        actions.addWidget(self.conversation_dates)
        detail.addLayout(actions)
        self.segment_label = QLabel(tr("选中一段对话，可打开完整记录及查看其他日期片段。"))
        self.segment_label.setWordWrap(True)
        detail.addWidget(self.segment_label)
        detail.addWidget(self.preview, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([340, 640])
        layout.addWidget(splitter, 1)
        self.date.dateChanged.connect(self.reload)
        self.search.textChanged.connect(self.render_tree)
        self.tree.itemSelectionChanged.connect(self.show_selection)
        self.tree.itemDoubleClicked.connect(lambda item, _: self.open_record() if item.parent() else None)
        self.scope.currentIndexChanged.connect(self.update_export_button)

    def set_multi_select(self, enabled):
        self.multi_select.setText(tr("多选") + (" ✓" if enabled else ""))
        selected = self.tree.selectedItems()
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection if enabled
                                   else QTreeWidget.SelectionMode.SingleSelection)
        if enabled:
            self.scope.setCurrentIndex(1)
        elif selected:
            current = self.tree.currentItem()
            self.tree.setCurrentItem(current if current in selected else selected[0])
        self.show_selection()

    def update_export_button(self, *_):
        report = self.report if self.scope.currentIndex() == 0 else self.selected_report()
        self.export_button.setEnabled(bool(report and report.conversations))

    def reload(self, *_):
        day = self.date.date().toString("yyyy-MM-dd")
        self.report = None
        self.open_record_button.setEnabled(False)
        self.open_raw_button.setEnabled(False)
        self.conversation_dates.setEnabled(False)
        self.export_button.setEnabled(False)
        self.tree.clear()
        self.preview.clear()
        self.summary.setText(tr("正在读取所选日期的对话…"))

        def done(result):
            report, statuses = result
            if report.day != self.date.date().toString("yyyy-MM-dd"):
                self.reload()
                return
            self.report = report
            self.loaded = True
            self.summary.setText(tr("日期：") + report.day + "  ·  " + str(len(report.agents)) + " Agent  ·  "
                                 + str(len(report.conversations)) + tr(" 段对话  ·  ")
                                 + str(report.question_count) + tr(" 次提问  ·  ")
                                 + str(report.message_count) + tr(" 条消息（北京时间）"))
            notes = []
            for agent, status, path in statuses:
                if status == "ready":
                    notes.append(agent + tr("：本地会话已接入"))
                elif agent == "trae" and status != "not_found":
                    notes.append("TRAE" + tr("：当前本地存储暂不支持直接采集"))
            if report.warnings:
                notes.append(tr("部分来源读取失败：") + str(len(report.warnings)))
            self.sources.setText("  ·  ".join(notes))
            self.sources.setToolTip("\n".join(report.warnings + tuple(p for _, _, p in statuses if p)))
            self.export_button.setEnabled(bool(report.conversations))
            self.render_tree()
        self.window.run_job("daily", lambda: (collect_day(day), ide_status()), done)

    def render_tree(self, *_):
        previous = {self._item_key(item) for item in self.tree.selectedItems()}
        current_key = self._item_key(self.tree.currentItem())
        if not previous and self._selected_key:
            previous.add(("conversation", self._selected_key))
        self.tree.blockSignals(True)
        self.tree.clear()
        self.preview.clear()
        if self.report is None:
            self.tree.blockSignals(False)
            return
        selected = []
        query = self.search.text().strip().casefold()
        for agent in self.report.agents:
            conversations = [c for c in self.report.conversations if c.agent == agent
                             and (not query or query in (c.agent + " " + c.cwd + " " + c.title
                                  + " " + "\n".join(m[2] for m in c.messages)).casefold())]
            if not conversations:
                continue
            node = QTreeWidgetItem([agent, str(sum(len(c.messages) for c in conversations))])
            node.setData(0, Qt.ItemDataRole.UserRole, ("agent", agent))
            self.tree.addTopLevelItem(node)
            if self._item_key(node) in previous:
                selected.append(node)
            for conversation in conversations:
                child = QTreeWidgetItem([conversation.title, str(len(conversation.messages))])
                child.setData(0, Qt.ItemDataRole.UserRole, ("conversation", conversation))
                child.setToolTip(0, conversation.cwd + "\n" + conversation.source + "\n"
                                 + " - ".join(conversation.time_range) + "\n" + tr("双击打开完整记录"))
                node.addChild(child)
                if self._item_key(child) in previous:
                    selected.append(child)
            node.setExpanded(True)
        if selected:
            current = next((item for item in selected if self._item_key(item) == current_key), selected[0])
            self.tree.setCurrentItem(current, 0, QItemSelectionModel.SelectionFlag.NoUpdate)
            for item in selected if self.multi_select.isChecked() else [current]:
                item.setSelected(True)
        elif self.tree.topLevelItemCount() and not self.multi_select.isChecked():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.tree.blockSignals(False)
        self.show_selection()
        if not self.tree.topLevelItemCount():
            self.preview.setPlainText(tr("所选日期没有匹配的对话记录。"))

    def selected_report(self):
        if self.report is None:
            return None
        items = self.tree.selectedItems()
        if not items:
            return None
        conversations = []
        for item in items:
            if item.parent():
                conversations.append(item.data(0, Qt.ItemDataRole.UserRole)[1])
            else:
                conversations.extend(item.child(i).data(0, Qt.ItemDataRole.UserRole)[1]
                                     for i in range(item.childCount()))
        return self.report.select_conversations(conversations)

    def show_selection(self):
        report = self.selected_report()
        self.preview.setPlainText(render_day(report, "txt") if report else "")
        conversation = self._conversation()
        count = len(report.conversations) if report else 0
        self.selection_summary.setText(tr("已选：") + str(count) + tr(" 段对话")
                                       + (" · " + tr("在空白处拖框，Shift 连选，Ctrl 增减选择。")
                                          if self.multi_select.isChecked() else ""))
        self.update_export_button()
        if self.report is not None:
            self._selected_key = self._key(conversation) if conversation else None
        self.open_record_button.setEnabled(conversation is not None)
        self.open_raw_button.setEnabled(bool(conversation and conversation.source_files))
        self.conversation_dates.blockSignals(True)
        self.conversation_dates.clear()
        if conversation:
            self.conversation_dates.addItems(list(conversation.active_dates or (report.day,)))
            self.conversation_dates.setCurrentText(report.day)
            how = tr("API 路由优先，本地日志补漏") if conversation.source.startswith("API proxy") else tr("本地日志采集")
            answers = sum(m[1] == "assistant" for m in conversation.messages)
            text = how + " · " + tr("本日片段：") + " - ".join(conversation.time_range)
            if not answers:
                text += " · " + tr("当天无回答记录")
            self.segment_label.setText(text)
            self.segment_label.setToolTip("\n".join(conversation.source_files))
        else:
            self.segment_label.setText(tr("当前预览包含全部选中会话。") if len(self.tree.selectedItems()) > 1
                                       else tr("选中一段对话，可打开完整记录及查看其他日期片段。"))
            self.segment_label.setToolTip("")
        self.conversation_dates.setEnabled(conversation is not None)
        self.conversation_dates.blockSignals(False)

    @staticmethod
    def _key(conversation):
        return (conversation.agent, conversation.cwd, conversation.session or conversation.title)

    def _item_key(self, item):
        if item is None:
            return None
        kind, value = item.data(0, Qt.ItemDataRole.UserRole)
        return (kind, value if kind == "agent" else self._key(value))

    def jump_date(self, day):
        if day:
            self.date.setDate(QDate.fromString(day, "yyyy-MM-dd"))

    def _conversation(self):
        items = self.tree.selectedItems()
        if len(items) == 1 and items[0].parent():
            return items[0].data(0, Qt.ItemDataRole.UserRole)[1]
        return None

    def open_record(self):
        conversation = self._conversation()
        if conversation is None:
            return
        paths = archive_paths(conversation, self.window.output_root)
        if paths:
            self.window.open_path(paths[0])
        elif conversation.source_files:
            self.open_raw()
        else:
            QMessageBox.information(self, tr("打开完整记录"), tr("完整归档暂未生成，请先立即扫描。"))

    def open_raw(self):
        conversation = self._conversation()
        if conversation is None:
            return
        from pathlib import Path
        paths = [Path(p) for p in conversation.source_files if Path(p).is_file()]
        def open_path(path):
            # OpenCode's source is a database, not a text document.
            self.window.open_path(str(path.parent if path.suffix in (".db", ".sqlite") else path))
        if len(paths) == 1:
            open_path(paths[0])
        elif paths:
            menu = QMenu(self)
            for path in paths:
                action = menu.addAction(path.name, lambda checked=False, p=path: open_path(p))
                action.setToolTip(str(path))
            menu.exec(self.open_raw_button.mapToGlobal(self.open_raw_button.rect().bottomLeft()))

    def export(self):
        report = self.report if self.scope.currentIndex() == 0 else self.selected_report()
        if report is None or not report.conversations:
            QMessageBox.information(self, tr("导出"), tr("请先选择有记录的日期或对话。"))
            return
        name = "agentlog-" + report.day
        if self.scope.currentIndex() and len(report.agents) == 1:
            name += "-" + report.agents[0]
        path, chosen_filter = QFileDialog.getSaveFileName(self, tr("导出当天对话"), name + ".md",
                                                        "Markdown (*.md);;Text (*.txt);;JSON (*.json)")
        if not path:
            return
        from pathlib import Path
        extension = Path(path).suffix.lower()
        if extension not in (".md", ".txt", ".json"):
            extension = ".json" if "*.json" in chosen_filter else ".txt" if "*.txt" in chosen_filter else ".md"
            path += extension
        self.window.run_job("daily-export", lambda: export_day(report, path),
                            lambda result: self.window.statusBar().showMessage(tr("已导出：") + result, 10000))
