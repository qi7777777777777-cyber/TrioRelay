from html import escape
from PySide6.QtCore import Qt, QEvent, QThread, QTimer
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
import space_manager as sm

INK, SOFT, LINE, ACCENT = "#1b2530", "#5a6673", "#dce1e6", "#17645f"
DANGER, DANGER_HOVER = "#b33a32", "#992e27"
TONES = {
    "run": ("#17645f", "#dcefec"),
    "ok": ("#23693b", "#e0f1e4"),
    "warn": ("#8a5200", "#fbeed6"),
    "bad": ("#a8322a", "#fae5e2"),
    "idle": ("#5a6673", "#e9edf0"),
}

STYLE = f"""
QDialog#spaceDialog, QDialog#spaceDialog * {{
    font-family: 'Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI';
    font-size: 9.5pt;
    color: {INK};
}}
QDialog#spaceDialog, QWidget#page, QScrollArea, QScrollArea > QWidget > QWidget {{
    background: #f5f6f8;
}}
QLabel {{ background: transparent; }}
QToolTip {{ background: white; border: 1px solid {LINE}; padding: 4px 6px; color: {INK}; }}
QFrame#bar {{ background: white; border: none; border-bottom: 1px solid {LINE}; }}
QFrame#foot {{ background: white; border: none; border-top: 1px solid {LINE}; }}
QFrame#panel {{ background: white; border: 1px solid {LINE}; border-radius: 8px; }}
QFrame#statCard {{ background: #fafbfc; border: 1px solid #e6eaee; border-radius: 6px; }}
QFrame#detailStrip {{ background: #f8fafb; border: 1px solid #e6eaee; border-radius: 6px; }}
QFrame#sep {{ background: #edf0f3; border: none; }}
QLabel#title {{ font-size: 13pt; font-weight: bold; }}
QLabel#head {{ font-size: 10pt; font-weight: bold; }}
QLabel#small {{ color: {SOFT}; font-size: 8.5pt; }}
QLabel#metric {{ font-size: 12.5pt; font-weight: bold; color: {INK}; }}
QLabel#metric[tone="ok"] {{ color: {TONES["ok"][0]}; }}
QLabel#metric[tone="warn"] {{ color: {TONES["warn"][0]}; }}
QLabel#metric[tone="bad"] {{ color: {TONES["bad"][0]}; }}
QLabel#pill {{ border-radius: 4px; padding: 2px 8px; font-size: 8.5pt; font-weight: bold; }}
QLabel#hint {{ border-radius: 6px; padding: 8px 11px; }}
QCheckBox {{ spacing: 7px; background: transparent; }}
QCheckBox::indicator {{
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid #aeb7c0; background: white;
}}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QCheckBox::indicator:disabled {{ background: #eef0f2; border-color: {LINE}; }}
QPushButton {{
    background: white; border: 1px solid #c3cad1; border-radius: 6px; padding: 5px 12px;
}}
QPushButton:hover {{ background: #eef2f4; }}
QPushButton:pressed {{ background: #e0e6e9; }}
QPushButton:focus {{ border: 1px solid {ACCENT}; }}
QPushButton:disabled {{ color: #8a949e; background: #f0f2f4; border-color: {LINE}; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: bold; }}
QPushButton#primary:hover {{ background: #1d7a74; }}
QPushButton#primary:disabled {{ background: #d3dadd; border-color: #d3dadd; color: #69757f; }}
QPushButton#danger {{ background: {DANGER}; border-color: {DANGER}; color: white; font-weight: bold; }}
QPushButton#danger:hover {{ background: {DANGER_HOVER}; }}
QPushButton#danger:disabled {{ background: #e4c6c3; border-color: #e4c6c3; color: #8d6865; }}
QPushButton#quiet {{ background: transparent; border-color: transparent; padding: 4px 8px; color: {SOFT}; }}
QPushButton#quiet:hover {{ background: #e4e9ed; color: {INK}; }}
QPushButton#quiet:checked {{ background: #dcefec; color: {ACCENT}; font-weight: bold; }}
QPushButton#quiet:disabled {{ color: #a1abb5; background: transparent; border-color: transparent; }}
QTableWidget {{
    background: white; border: 1px solid #e4e8ec; border-radius: 6px;
    gridline-color: #eef1f4; outline: 0; selection-background-color: #e8f3f1; selection-color: {INK};
}}
QTableWidget::item {{ padding: 4px 6px; }}
QHeaderView::section {{
    background: #f5f7f9; color: {SOFT}; font-size: 8.5pt; font-weight: bold;
    border: none; border-bottom: 1px solid {LINE}; padding: 5px 6px;
}}
QProgressBar#busyBar {{
    border: none; background: #e5ecef; border-radius: 2px; max-height: 4px;
}}
QProgressBar#busyBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}
QProgressBar#groupBar {{
    border: none; background: #edf0f3; border-radius: 3px; max-height: 6px;
}}
QProgressBar#groupBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QScrollBar:vertical {{ background: transparent; width: 9px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #bcc4cb; border-radius: 4px; min-height: 24px; margin: 1px; }}
QScrollBar::handle:vertical:hover {{ background: #939da6; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #bcc4cb; border-radius: 4px; min-width: 24px; margin: 1px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
""" + "".join(
    f'QLabel#pill[tone="{k}"], QLabel#hint[tone="{k}"] {{ color: {fg}; background: {bg}; }}'
    for k, (fg, bg) in TONES.items()
)

ROLE_ROW_IDX = Qt.UserRole + 1
ROLE_ELIGIBLE = Qt.UserRole + 2


def _tip(text):
    return f"<span>{escape(str(text))}</span>" if text else ""


def _set_tone(widget, tone):
    if widget.property("tone") != tone:
        widget.setProperty("tone", tone)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def _label(text="", name="", wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setTextFormat(Qt.PlainText)
    w.setWordWrap(wrap)
    return w


def _safe_int(val):
    try:
        return max(0, int(val))
    except (TypeError, ValueError):
        return 0


def format_bytes(num):
    n = _safe_int(num)
    if n < 1024:
        return f"{n} B"
    value = float(n)
    for unit in ("KiB", "MiB", "GiB", "TiB"):
        value /= 1024.0
        if value < 1024.0 or unit == "TiB":
            fmt = (
                f"{value:.2f}"
                if value < 10
                else (f"{value:.1f}" if value < 100 else f"{value:.0f}")
            )
            return f"{fmt} {unit}"
    return f"{n} B"


class _ElidedLabel(QLabel):
    def __init__(self, name="", mode=Qt.ElideRight):
        super().__init__()
        if name:
            self.setObjectName(name)
        self._full = ""
        self._mode = mode
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def text(self):
        return self._full

    def setText(self, text):
        self._full = str(text or "")
        self._fit()

    def _fit(self):
        shown = self.fontMetrics().elidedText(
            self._full, self._mode, max(0, self.width() - 2)
        )
        super().setText(shown)
        self.setToolTip(_tip(self._full) if shown != self._full else "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._fit()


class _TaskThread(QThread):
    """独立后台线程：仅执行纯 Python 调用，不触碰 Qt 控件。"""

    def __init__(self, kind, fn, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._fn = fn
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self._fn()
        except Exception as exc:
            self.error = exc


class SpaceDialog(QDialog):
    """空间管理模态窗口，由 studio.py 接入。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("spaceDialog")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle("空间管理")
        self.setModal(True)
        self.setMinimumSize(520, 420)
        self._apply_initial_size(parent)
        self.setStyleSheet(STYLE)

        self._thread = None
        self._busy = False
        self._busy_kind = None
        self._initial_scan_started = False
        self._pending_notice = None
        self._entries = []  # list of (original_item_dict, eligible_bool)
        self._filter_mode = 0  # 0=全部, 1=可清理, 2=受保护

        self._build_ui()
        self._load_auto_state()
        self._update_controls()

    def _apply_initial_size(self, parent):
        target_w, target_h = 840, 640
        screen = None
        if parent is not None and parent.windowHandle() is not None:
            screen = parent.windowHandle().screen()
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            target_w = min(target_w, max(520, avail.width() - 60))
            target_h = min(target_h, max(420, avail.height() - 80))
        self.resize(target_w, target_h)

    # ---- 界面搭建 ----
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶栏
        bar = QFrame()
        bar.setObjectName("bar")
        bar.setFixedHeight(52)
        bar_box = QHBoxLayout(bar)
        bar_box.setContentsMargins(18, 0, 16, 0)
        bar_box.setSpacing(10)
        bar_box.addWidget(_label("空间管理", "title"))
        self.status_pill = _label("待扫描", "pill")
        _set_tone(self.status_pill, "idle")
        bar_box.addWidget(self.status_pill, 0, Qt.AlignVCenter)
        bar_box.addStretch(1)
        self.rescan_btn = QPushButton("重新扫描")
        self.rescan_btn.setToolTip("重新扫描本机托管空间并刷新列表")
        self.rescan_btn.clicked.connect(self._scan_click)
        bar_box.addWidget(self.rescan_btn)
        root.addWidget(bar)

        # 细进度条（仅运行中显示）
        self.busy_bar = QProgressBar()
        self.busy_bar.setObjectName("busyBar")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.hide()
        root.addWidget(self.busy_bar)

        # 中部滚动区
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page = QWidget()
        page.setObjectName("page")
        scroll.setWidget(page)
        root.addWidget(scroll, 1)

        body = QVBoxLayout(page)
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(10)

        # 提示/结果横幅
        self.notice_label = _label("", "hint", True)
        self.notice_label.hide()
        body.addWidget(self.notice_label)

        # 概览统计卡片
        body.addWidget(self._build_overview_panel())

        # 分类统计 + 自动清理
        body.addWidget(self._build_groups_panel())
        body.addWidget(self._build_auto_panel())

        # 清理项预览表
        body.addWidget(self._build_items_panel(), 1)

        # 底栏
        foot = QFrame()
        foot.setObjectName("foot")
        foot_box = QHBoxLayout(foot)
        foot_box.setContentsMargins(18, 10, 16, 10)
        foot_box.setSpacing(10)
        self.foot_info = _ElidedLabel("small")
        self.foot_info.setText("等待扫描…")
        foot_box.addWidget(self.foot_info, 1)

        self.clean_btn = QPushButton("清理已选…")
        self.clean_btn.setObjectName("danger")
        self.clean_btn.setToolTip("仅清理手动勾选的可清理项，执行前需二次确认")
        self.clean_btn.clicked.connect(self._confirm_and_clean)
        foot_box.addWidget(self.clean_btn)

        self.close_btn = QPushButton("关闭")
        self.close_btn.clicked.connect(self.close)
        foot_box.addWidget(self.close_btn)
        root.addWidget(foot)

    def _build_overview_panel(self):
        panel = QFrame()
        panel.setObjectName("panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(14, 11, 14, 11)
        box.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        self.metric_total = self._make_stat_card(
            grid, 0, "逻辑总计", "全部扫描项的逻辑字节和"
        )
        self.metric_unique = self._make_stat_card(
            grid, 1, "按 ID 去重", "同一文件多次引用仅计一次，不等于实际磁盘占用"
        )
        self.metric_reclaim = self._make_stat_card(
            grid, 2, "预计可释放", "当前可清理项的可释放估算总和"
        )
        self.metric_errors = self._make_stat_card(
            grid, 3, "跳过项", "扫描时无权限或无法读取的条目数"
        )
        box.addLayout(grid)

        note = _label(
            "口径说明：逻辑总计与按文件 ID 去重估算均不等于实际磁盘占用（受压缩、稀疏文件、簇对齐与跨卷硬链接等影响）；可释放大小为估算值。",
            "small",
            True,
        )
        box.addWidget(note)
        return panel

    def _make_stat_card(self, grid, col, title, tooltip):
        card = QFrame()
        card.setObjectName("statCard")
        card.setToolTip(_tip(tooltip))
        v = QVBoxLayout(card)
        v.setContentsMargins(10, 7, 10, 7)
        v.setSpacing(2)
        v.addWidget(_label(title, "small"))
        val = _label("—", "metric")
        v.addWidget(val)
        grid.addWidget(card, 0, col)
        grid.setColumnStretch(col, 1)
        return val

    def _build_groups_panel(self):
        panel = QFrame()
        panel.setObjectName("panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(14, 10, 14, 10)
        box.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(_label("分类逻辑统计", "head"))
        head.addStretch(1)
        self.groups_summary = _label("", "small")
        head.addWidget(self.groups_summary)
        box.addLayout(head)

        self.groups_container = QWidget()
        self.groups_layout = QGridLayout(self.groups_container)
        self.groups_layout.setContentsMargins(0, 2, 0, 0)
        self.groups_layout.setHorizontalSpacing(14)
        self.groups_layout.setVerticalSpacing(6)
        box.addWidget(self.groups_container)

        self.groups_empty = _label("等待扫描结果…", "small")
        box.addWidget(self.groups_empty)
        return panel

    def _build_auto_panel(self):
        panel = QFrame()
        panel.setObjectName("panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(14, 10, 14, 10)
        box.setSpacing(4)

        self.auto_check = QCheckBox("任务验收通过后自动清理")
        self.auto_check.clicked.connect(self._on_auto_clicked)
        box.addWidget(self.auto_check)
        box.addWidget(
            _label(
                "自动清理仅在任务通过后清理已登记临时目录与过期托管备份；开关变更仅保存配置，不会立即执行清理。",
                "small",
                True,
            )
        )
        return panel

    def _build_items_panel(self):
        panel = QFrame()
        panel.setObjectName("panel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(14, 10, 14, 10)
        box.setSpacing(8)

        # 标题行 + 筛选与快捷勾选行（双行紧凑排版，适配小屏）
        head_row = QHBoxLayout()
        head_row.setSpacing(8)
        head_row.addWidget(_label("清理项预览", "head"))
        head_row.addStretch(1)
        self.items_summary = _label("默认不勾选 · 仅可清理项允许勾选", "small")
        head_row.addWidget(self.items_summary)
        box.addLayout(head_row)

        tool_row = QHBoxLayout()
        tool_row.setSpacing(4)
        self.filter_group = QButtonGroup(self)
        self.filter_btns = []
        for idx, text in enumerate(("全部", "可清理", "受保护")):
            b = QPushButton(text)
            b.setObjectName("quiet")
            b.setCheckable(True)
            self.filter_group.addButton(b, idx)
            self.filter_btns.append(b)
            tool_row.addWidget(b)
        self.filter_btns[0].setChecked(True)
        self.filter_group.idClicked.connect(self._on_filter_changed)
        tool_row.addStretch(1)

        self.select_eligible_btn = QPushButton("全选可清理")
        self.select_eligible_btn.setObjectName("quiet")
        self.select_eligible_btn.setToolTip(
            "仅勾选所有允许清理的条目，不会勾选受保护项"
        )
        self.select_eligible_btn.clicked.connect(self._select_all_eligible)
        tool_row.addWidget(self.select_eligible_btn)

        self.clear_select_btn = QPushButton("取消全选")
        self.clear_select_btn.setObjectName("quiet")
        self.clear_select_btn.clicked.connect(self._clear_selection)
        tool_row.addWidget(self.clear_select_btn)
        box.addLayout(tool_row)

        # 表格
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["选择", "状态", "路径", "逻辑大小", "预计可释放", "说明 / 保护原因"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.setMinimumHeight(210)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)

        hdr = self.table.horizontalHeader()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.Stretch)

        self.table.itemChanged.connect(self._on_table_item_changed)
        self.table.currentCellChanged.connect(self._on_current_row_changed)
        box.addWidget(self.table, 1)

        self.items_empty = _label("暂无条目。", "small", True)
        self.items_empty.hide()
        box.addWidget(self.items_empty)

        # 选中行详情预览条（方便小屏完整阅读长路径与保护原因）
        strip = QFrame()
        strip.setObjectName("detailStrip")
        sbox = QVBoxLayout(strip)
        sbox.setContentsMargins(10, 7, 10, 7)
        sbox.setSpacing(2)
        self.detail_path = _label(
            "点击上方任意条目可查看完整路径与原因说明。", "small", True
        )
        self.detail_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.detail_reason = _label("", "small", True)
        self.detail_reason.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.detail_reason.hide()
        sbox.addWidget(self.detail_path)
        sbox.addWidget(self.detail_reason)
        box.addWidget(strip)
        return panel

    # ---- 生命周期与窗口事件 ----
    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_scan_started:
            self._initial_scan_started = True
            QTimer.singleShot(0, self, self.start_scan)

    def _is_running(self):
        return self._busy or (self._thread is not None and self._thread.isRunning())

    def _block_close_if_busy(self):
        if not self._is_running():
            return False
        action = "清理" if self._busy_kind == "clean" else "扫描"
        self._show_notice(f"正在后台{action}，请等待完成后再关闭窗口。", "warn")
        return True

    def closeEvent(self, event):
        if self._block_close_if_busy():
            event.ignore()
            return
        event.accept()

    def reject(self):
        if self._block_close_if_busy():
            return
        super().reject()

    def accept(self):
        if self._block_close_if_busy():
            return
        super().accept()

    def done(self, result):
        if self._block_close_if_busy():
            return
        super().done(result)

    # ---- 状态与提示 ----
    def _show_notice(self, text, tone="idle"):
        if not text:
            self.notice_label.hide()
            self.notice_label.setText("")
            return
        self.notice_label.setText(str(text))
        _set_tone(self.notice_label, tone)
        self.notice_label.show()

    def _set_status(self, text, tone):
        self.status_pill.setText(text)
        _set_tone(self.status_pill, tone)

    def _load_auto_state(self):
        try:
            enabled = bool(sm.auto_enabled())
        except Exception as exc:
            self._show_notice(f"读取自动清理开关失败：{exc}", "warn")
            enabled = False
        self.auto_check.blockSignals(True)
        self.auto_check.setChecked(enabled)
        self.auto_check.blockSignals(False)

    def _on_auto_clicked(self, checked):
        if self._is_running():
            self._load_auto_state()
            return
        try:
            sm.set_auto(bool(checked))
        except Exception as exc:
            self.auto_check.blockSignals(True)
            self.auto_check.setChecked(not bool(checked))
            self.auto_check.blockSignals(False)
            self._show_notice(f"保存自动清理设置失败：{exc}", "bad")
            return
        state = (
            "已开启（仅任务通过后自动清理登记临时目录与过期托管备份）"
            if checked
            else "已关闭自动清理"
        )
        self._show_notice(state, "ok" if checked else "idle")

    # ---- 后台任务调度（严格线程生命周期） ----
    def _run_background(self, kind, fn):
        if self._is_running():
            return False
        self._busy = True
        self._busy_kind = kind
        self._update_controls()
        thread = _TaskThread(kind, fn, self)
        self._thread = thread
        thread.finished.connect(self._on_thread_finished)
        thread.start()
        return True

    def _on_thread_finished(self):
        thread = self._thread
        if thread is None:
            return
        thread.wait()
        self._thread = None
        kind = thread.kind
        result = thread.result
        error = thread.error
        thread.deleteLater()

        self._busy = False
        self._busy_kind = None

        if kind == "scan":
            self._handle_scan_done(result, error)
        elif kind == "clean":
            self._handle_clean_done(result, error)
        self._update_controls()

    def _scan_click(self):
        if self._is_running() and self._busy_kind == "scan":
            self._thread.requestInterruption()
            self.rescan_btn.setEnabled(False)
            return
        self.start_scan()

    def start_scan(self, preserve_notice=None):
        """在后台线程执行 sm.scan()；扫描期间禁止关闭或重复运行。"""
        if self._is_running():
            return False
        self._pending_notice = preserve_notice
        if preserve_notice is None:
            self._show_notice("")
        self._set_status("扫描中", "run")
        self.foot_info.setText("正在后台扫描空间，期间请勿关闭窗口…")
        return self._run_background(
            "scan", lambda: sm.scan(QThread.currentThread().isInterruptionRequested)
        )

    def _handle_scan_done(self, data, error):
        preserved = self._pending_notice
        self._pending_notice = None
        if error and str(error).startswith("已取消扫描"):
            self._set_status("已取消", "idle")
            self._show_notice(
                preserved[0] if preserved else "扫描已取消。重新扫描可获取最新结果。",
                "warn",
            )
            return

        if error is not None:
            self._set_status("扫描失败", "bad")
            msg = f"空间扫描失败：{error}"
            if preserved:
                msg = f"{preserved[0]}\n{msg}"
            self._show_notice(msg, "bad")
            self._refresh_footer_summary()
            return

        if not isinstance(data, dict):
            self._set_status("数据异常", "bad")
            self._show_notice("空间扫描返回格式异常（应为 dict）。", "bad")
            self._refresh_footer_summary()
            return

        self._populate_scan(data)
        self._set_status("已就绪", "ok")

        if preserved:
            self._show_notice(preserved[0], preserved[1])
        else:
            errors = _safe_int(data.get("errors", 0))
            if errors > 0:
                self._show_notice(
                    f"扫描完成，有 {errors} 个条目因权限或状态限制被跳过。", "warn"
                )
            else:
                self._show_notice("")
        self._refresh_footer_summary()

    def _handle_clean_done(self, result, error):
        if error is not None:
            notice = (f"清理执行失败：{error}", "bad")
        else:
            text = str(result or "").strip() or "清理已完成。"
            notice = (text, "ok")
        self._show_notice(notice[0], notice[1])
        # 清理完毕后自动刷新扫描，同时保留本次清理结果提示
        self.start_scan(preserve_notice=notice)

    # ---- 数据渲染 ----
    def _populate_scan(self, data):
        total = _safe_int(data.get("total", 0))
        unique = _safe_int(data.get("unique", 0))
        errors = _safe_int(data.get("errors", 0))
        groups = data.get("groups") if isinstance(data.get("groups"), dict) else {}
        raw_items = data.get("items") if isinstance(data.get("items"), list) else []

        eligible_reclaim = 0
        ordered = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            eligible = bool(item.get("eligible", False))
            if eligible:
                eligible_reclaim += _safe_int(item.get("reclaim", 0))
            ordered.append((item, eligible))

        # 展示顺序：可清理项优先，按可释放估算与逻辑大小降序；不修改原 dict
        ordered.sort(
            key=lambda pair: (
                0 if pair[1] else 1,
                -_safe_int(pair[0].get("reclaim", 0)),
                -_safe_int(pair[0].get("size", 0)),
                str(pair[0].get("path", "")),
            )
        )
        self._entries = ordered

        # 概览指标
        self.metric_total.setText(format_bytes(total))
        self.metric_total.setToolTip(_tip(f"{total:,} 字节（逻辑大小）"))
        self.metric_unique.setText(format_bytes(unique))
        self.metric_unique.setToolTip(
            _tip(f"{unique:,} 字节（按文件 ID 去重估算，不等于磁盘占用）")
        )
        self.metric_reclaim.setText(format_bytes(eligible_reclaim))
        self.metric_reclaim.setToolTip(
            _tip(f"{eligible_reclaim:,} 字节（所有可清理项估算总和）")
        )
        _set_tone(self.metric_reclaim, "ok" if eligible_reclaim > 0 else "")
        self.metric_errors.setText(str(errors))
        self.metric_errors.setToolTip(_tip(f"跳过 {errors} 项"))
        _set_tone(self.metric_errors, "warn" if errors > 0 else "")

        self._populate_groups(groups, total)
        self._populate_table()

    def _populate_groups(self, groups, total_bytes):
        while self.groups_layout.count():
            child = self.groups_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.deleteLater()

        cleaned = [(str(k), _safe_int(v)) for k, v in groups.items()]
        cleaned.sort(key=lambda kv: (-kv[1], kv[0]))

        if not cleaned:
            self.groups_summary.setText("0 个分类")
            self.groups_empty.setText("暂无分类统计。")
            self.groups_empty.show()
            self.groups_container.hide()
            return

        self.groups_empty.hide()
        self.groups_container.show()
        self.groups_summary.setText(f"共 {len(cleaned)} 类（按逻辑大小）")

        denom = max(total_bytes, sum(v for _, v in cleaned), 1)
        cols = 2 if len(cleaned) > 1 else 1
        for idx, (name, size) in enumerate(cleaned):
            row, col = divmod(idx, cols)
            cell = QWidget()
            v = QVBoxLayout(cell)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(3)

            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(6)
            lbl = _ElidedLabel()
            lbl.setText(name)
            top.addWidget(lbl, 1)
            pct = (size * 100.0) / denom
            val = _label(f"{format_bytes(size)} ({pct:.0f}%)", "small")
            val.setToolTip(_tip(f"{name}：{size:,} 字节（逻辑大小）"))
            top.addWidget(val)
            v.addLayout(top)

            bar = QProgressBar()
            bar.setObjectName("groupBar")
            bar.setRange(0, 1000)
            bar.setValue(min(1000, int(round(size * 1000 / denom))))
            bar.setTextVisible(False)
            v.addWidget(bar)

            self.groups_layout.addWidget(cell, row, col)
            self.groups_layout.setColumnStretch(col, 1)

    def _populate_table(self):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(self._entries))

        eligible_count = 0
        protected_count = 0

        for row, (item, eligible) in enumerate(self._entries):
            if eligible:
                eligible_count += 1
            else:
                protected_count += 1

            path = str(item.get("path", ""))
            reason = str(item.get("reason", ""))
            size = _safe_int(item.get("size", 0))
            reclaim = _safe_int(item.get("reclaim", 0))

            # 0: 选择列（默认不勾选，仅 eligible 允许勾选；仅存行索引以保证原始 dict 原样传回）
            chk = QTableWidgetItem()
            chk.setData(ROLE_ROW_IDX, row)
            chk.setData(ROLE_ELIGIBLE, eligible)
            chk.setTextAlignment(Qt.AlignCenter)
            if eligible:
                chk.setFlags(
                    Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsUserCheckable
                )
                chk.setCheckState(Qt.Unchecked)
                chk.setToolTip(_tip("勾选后纳入本次清理"))
            else:
                chk.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                chk.setText("—")
                chk.setForeground(QColor(SOFT))
                chk.setToolTip(_tip("受保护条目，不可勾选清理"))
            self.table.setItem(row, 0, chk)

            # 1: 状态列
            st = QTableWidgetItem("可清理" if eligible else "受保护")
            st.setTextAlignment(Qt.AlignCenter)
            fg = TONES["ok"][0] if eligible else TONES["warn"][0]
            bg = TONES["ok"][1] if eligible else TONES["warn"][1]
            st.setForeground(QColor(fg))
            st.setBackground(QColor(bg))
            self.table.setItem(row, 1, st)

            # 2: 路径列
            p_item = QTableWidgetItem(path)
            p_item.setToolTip(_tip(path))
            if not eligible:
                p_item.setForeground(QColor(SOFT))
            self.table.setItem(row, 2, p_item)

            # 3: 逻辑大小
            sz_item = QTableWidgetItem(format_bytes(size))
            sz_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            sz_item.setToolTip(_tip(f"{size:,} 字节（逻辑大小）"))
            self.table.setItem(row, 3, sz_item)

            # 4: 预计可释放
            rc_text = format_bytes(reclaim) if eligible else "—"
            rc_item = QTableWidgetItem(rc_text)
            rc_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            rc_tip = (
                f"{reclaim:,} 字节（估算可释放）"
                if eligible
                else "受保护条目不参与清理"
            )
            rc_item.setToolTip(_tip(rc_tip))
            if eligible and reclaim > 0:
                rc_item.setForeground(QColor(TONES["ok"][0]))
            else:
                rc_item.setForeground(QColor(SOFT))
            self.table.setItem(row, 4, rc_item)

            # 5: 说明 / 保护原因
            rs_item = QTableWidgetItem(
                reason or ("可按需清理" if eligible else "受保护")
            )
            rs_item.setToolTip(_tip(reason))
            if not eligible:
                rs_item.setForeground(QColor(TONES["warn"][0]))
            self.table.setItem(row, 5, rs_item)

            self.table.setRowHeight(row, 30)

        self.table.blockSignals(False)

        total_n = len(self._entries)
        self.filter_btns[0].setText(f"全部 ({total_n})")
        self.filter_btns[1].setText(f"可清理 ({eligible_count})")
        self.filter_btns[2].setText(f"受保护 ({protected_count})")
        self.items_summary.setText(
            f"可清理 {eligible_count} 项 · 受保护 {protected_count} 项 · 默认不勾选"
        )

        self._apply_filter()
        self._update_detail_strip(-1)
        self._update_controls()

    # ---- 过滤与勾选 ----
    def _on_filter_changed(self, mode):
        self._filter_mode = mode
        self._apply_filter()

    def _apply_filter(self):
        visible = 0
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            eligible = bool(cell.data(ROLE_ELIGIBLE)) if cell is not None else False
            show = (
                self._filter_mode == 0
                or (self._filter_mode == 1 and eligible)
                or (self._filter_mode == 2 and not eligible)
            )
            self.table.setRowHidden(row, not show)
            if show:
                visible += 1

        if self.table.rowCount() == 0:
            self.items_empty.setText("未扫描到需要展示的空间条目。")
            self.items_empty.show()
        elif visible == 0:
            label_map = {1: "当前没有可清理项。", 2: "当前没有受保护项。"}
            self.items_empty.setText(label_map.get(self._filter_mode, "没有匹配条目。"))
            self.items_empty.show()
        else:
            self.items_empty.hide()

    def _on_table_item_changed(self, item):
        if item is None or item.column() != 0:
            return
        # 双重防护：非 eligible 条目绝不允许处于勾选状态
        if not bool(item.data(ROLE_ELIGIBLE)) and item.checkState() != Qt.Unchecked:
            self.table.blockSignals(True)
            item.setCheckState(Qt.Unchecked)
            self.table.blockSignals(False)
            return
        self._refresh_footer_summary()
        self._update_controls()

    def _on_current_row_changed(self, row, *_):
        self._update_detail_strip(row)

    def _entry_for_row(self, row):
        if row < 0 or row >= self.table.rowCount():
            return None, False
        cell = self.table.item(row, 0)
        if cell is None:
            return None, False
        idx = cell.data(ROLE_ROW_IDX)
        if not isinstance(idx, int) or idx < 0 or idx >= len(self._entries):
            return None, False
        return self._entries[idx]

    def _update_detail_strip(self, row):
        item, eligible = self._entry_for_row(row)
        if not isinstance(item, dict):
            self.detail_path.setText("点击上方任意条目可查看完整路径与原因说明。")
            self.detail_reason.hide()
            return
        tag = "可清理" if eligible else "受保护"
        path = str(item.get("path", ""))
        reason = str(item.get("reason", "")) or "未提供说明"
        size = _safe_int(item.get("size", 0))
        reclaim = _safe_int(item.get("reclaim", 0))
        extra = (
            f"逻辑 {format_bytes(size)} · 预计可释放 {format_bytes(reclaim)}"
            if eligible
            else f"逻辑 {format_bytes(size)} · 不可勾选"
        )
        self.detail_path.setText(f"[{tag}] {path}  （{extra}）")
        prefix = "清理说明：" if eligible else "保护原因："
        self.detail_reason.setText(prefix + reason)
        self.detail_reason.show()

    def _select_all_eligible(self):
        if self._is_running():
            return
        if self._filter_mode == 2:
            self._filter_mode = 1
            self.filter_btns[1].setChecked(True)
            self._apply_filter()
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is not None and bool(cell.data(ROLE_ELIGIBLE)):
                cell.setCheckState(Qt.Checked)
        self.table.blockSignals(False)
        self._refresh_footer_summary()
        self._update_controls()

    def _clear_selection(self):
        if self._is_running():
            return
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is not None and bool(cell.data(ROLE_ELIGIBLE)):
                cell.setCheckState(Qt.Unchecked)
        self.table.blockSignals(False)
        self._refresh_footer_summary()
        self._update_controls()

    def selected_items(self):
        """返回勾选的原始 item 字典列表（原样传回 sm.clean，且仅含 eligible=True 项）。"""
        picked = []
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is None:
                continue
            if bool(cell.data(ROLE_ELIGIBLE)) and cell.checkState() == Qt.Checked:
                raw, eligible = self._entry_for_row(row)
                if (
                    eligible
                    and isinstance(raw, dict)
                    and bool(raw.get("eligible", False))
                ):
                    picked.append(raw)
        return picked

    def _refresh_footer_summary(self):
        if self._is_running():
            return
        picked = self.selected_items()
        eligible_total = sum(1 for _, ok in self._entries if ok)
        if not picked:
            if eligible_total == 0:
                self.foot_info.setText("当前暂无可清理项。")
            else:
                self.foot_info.setText(
                    f"尚未勾选清理项（共 {eligible_total} 项可清理）。"
                )
            return
        sel_size = sum(_safe_int(x.get("size", 0)) for x in picked)
        sel_reclaim = sum(_safe_int(x.get("reclaim", 0)) for x in picked)
        self.foot_info.setText(
            f"已选 {len(picked)} 项 · 逻辑 {format_bytes(sel_size)} · 预计可释放 {format_bytes(sel_reclaim)}"
        )

    def _update_controls(self):
        busy = self._is_running()
        eligible_total = sum(1 for _, ok in self._entries if ok)
        picked_count = len(self.selected_items()) if not busy else 0

        self.busy_bar.setVisible(busy)
        scanning = busy and self._busy_kind == "scan"
        self.rescan_btn.setText("取消扫描" if scanning else "重新扫描")
        self.rescan_btn.setEnabled(not busy or scanning)
        self.auto_check.setEnabled(not busy)
        self.select_eligible_btn.setEnabled(not busy and eligible_total > 0)
        self.clear_select_btn.setEnabled(not busy and picked_count > 0)
        self.clean_btn.setEnabled(not busy and picked_count > 0)
        self.close_btn.setEnabled(not busy)
        self.table.setEnabled(not busy)
        for btn in self.filter_btns:
            btn.setEnabled(not busy)

    # ---- 清理确认与执行 ----
    def _ask_clean_confirm(self, picked):
        sel_size = sum(_safe_int(x.get("size", 0)) for x in picked)
        sel_reclaim = sum(_safe_int(x.get("reclaim", 0)) for x in picked)
        preview_lines = [f"· {x.get('path', '')}" for x in picked[:6]]
        if len(picked) > 6:
            preview_lines.append(f"… 以及其余 {len(picked) - 6} 项")

        detail = (
            f"即将清理 {len(picked)} 个已勾选项：\n"
            f"逻辑大小：{format_bytes(sel_size)}\n"
            f"预计可释放：{format_bytes(sel_reclaim)}（估算值，不等于实际磁盘占用变化）\n\n"
            + "\n".join(preview_lines)
            + "\n\n清理后通常无法恢复。确认继续？"
        )

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("确认清理")
        box.setText("确认清理选中的空间条目？")
        box.setInformativeText(detail)
        yes_btn = box.addButton("确认清理", QMessageBox.AcceptRole)
        no_btn = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(no_btn)
        box.setEscapeButton(no_btn)
        box.exec()
        return box.clickedButton() is yes_btn

    def _confirm_and_clean(self):
        if self._is_running():
            return
        picked = self.selected_items()
        if not picked:
            return
        if not self._ask_clean_confirm(picked):
            return

        self._show_notice("")
        self._set_status("清理中", "run")
        self.foot_info.setText(f"正在后台清理 {len(picked)} 项，期间请勿关闭窗口…")
        # 原样传回原始 item 字典列表
        items_to_clean = list(picked)
        self._run_background("clean", lambda: sm.clean(items_to_clean))
