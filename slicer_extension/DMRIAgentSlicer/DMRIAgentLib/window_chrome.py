"""Dialog-only presentation for SlicerAgent. Never apply this to Slicer's main window."""

from pathlib import Path

import qt


STYLE = """
QDialog { background:#f5f5f7; color:#1d1d1f; }
QLabel,QCheckBox,QRadioButton { color:#1d1d1f; background:transparent; font-size:13px; }
QLabel#heading { font-size:21px; font-weight:600; }
QLabel#section { font-size:13px; font-weight:600; }
QLabel#hint,QLabel#SlicerAgentCredits { color:#64646b; font-size:12px; }
QLabel#issue {color:#ae3721; font-size:12px;}
QFrame#rule { background:#e4e4e8; border:0; }
QFrame#group { background:#fff; border:1px solid #e2e2e6; border-radius:11px; }
QFrame#sidebar { background:#e9eaee; border:0; border-right:1px solid #dadbe0; }
QLineEdit,QComboBox { color:#1d1d1f; background:#fff; border:1px solid #d6d6da;
 border-radius:7px; padding:5px 9px; min-height:18px; font-size:13px;
 selection-background-color:#afd6ff; selection-color:#1d1d1f; }
QLineEdit:focus,QComboBox:focus { border-color:#4099f7; }
QLineEdit:disabled,QComboBox:disabled {color:#737379; background:#f3f3f5;}
QComboBox QLineEdit {border:0; padding:0; background:transparent;}
QComboBox::drop-down { width:23px; border:none; }
QComboBox QAbstractItemView {background:#ffffff; color:#1d1d1f; padding:4px;
 selection-background-color:#0675e9; selection-color:white; outline:none;}
QPushButton { color:#1d1d1f; background:#fff; border:1px solid #d4d4d9; border-radius:7px;
 min-height:18px; font-size:13px; padding:5px 13px; }
QPushButton:hover { background:#f4f5f8; border-color:#bbbbc2; }
QPushButton:pressed { background:#e2e3e7; }
QPushButton:focus { border-color:#5098e9; }
QPushButton[primary="true"],QPushButton#SaveModelSettings { background:#0071e3; border-color:#0071e3; color:white; }
QPushButton[primary="true"]:hover,QPushButton#SaveModelSettings:hover { background:#0064cf; border-color:#0064cf; }
QPushButton:disabled,QPushButton[primary="true"]:disabled,QPushButton#SaveModelSettings:disabled {
 background:#ececf0; color:#909097; border-color:#e0e0e4; }
QPushButton[nav="true"] { background:transparent; border:none; text-align:left; padding:7px 10px; border-radius:8px; }
QPushButton[nav="true"]:hover { background:#dedfe5; }
QPushButton[nav="true"]:checked { background:#087bea; color:white; }
QPushButton[nav="true"]:focus { border:1px solid #69afff; padding:6px 9px; }
QCheckBox { spacing:7px; }
QCheckBox::indicator:unchecked,QTreeWidget::indicator:unchecked {
 background:#fff; border:1px solid #bdbdc3; width:13px; height:13px; border-radius:4px; }
QTreeWidget::indicator:checked,QCheckBox::indicator:checked {
 image:url("@ASSETS@/window_check.svg"); width:15px;height:15px;border:none; }
QComboBox::down-arrow { image:url("@ASSETS@/window_chevron.svg"); width:11px;height:13px; }
QTabBar { background:transparent; border:none; }
QTabWidget::pane { border:0; background:transparent; }
QTabWidget::tab-bar {alignment:center;}
QTabBar::tab { background:#e5e5e9; border:2px solid #e5e5e9; color:#414148;
 padding:5px 31px; font-size:13px; min-width:80px; }
QTabBar::tab:first {border-top-left-radius:9px; border-bottom-left-radius:9px;}
QTabBar::tab:last {border-top-right-radius:9px; border-bottom-right-radius:9px;}
QTabBar::tab:selected { background:#ffffff; color:#151517; font-weight:600; border-radius:8px; }
QTabBar::tab:!selected:hover {background:#dadbe1;}
QRadioButton {spacing:0; padding:4px 13px; border:1px solid #d9d9dc; border-radius:7px; color:#57575d;}
QRadioButton::indicator {width:0; height:0; border:0;}
QRadioButton:checked {background:#fff; border-color:#aed1f8; color:#0066ce; font-weight:600;}
QRadioButton:hover {border-color:#70adef;}
QTreeWidget,QListWidget {background:transparent; color:#1d1d1f; border:0; outline:0; font-size:13px; }
QTreeWidget::item {padding:6px 3px; border:0;}
QTreeWidget::item:hover {background:#f4f5f7;}
QTreeWidget::item:selected {background:#deedff; color:#104884;}
QHeaderView { background:white; border:none; }
QHeaderView::section { background:#fff; color:#6a6a71; font-size:12px; font-weight:400;
 padding:6px; border:0; border-bottom:1px solid #e8e8ec; }
QListWidget::item {padding:10px 9px; border-radius:8px; color:#393940; }
QListWidget::item:hover {background:#e8e9ee;}
QListWidget::item:selected {background:#0076e8; color:#fff;}
""".replace("@ASSETS@", Path(__file__).resolve().parent.as_posix())

# Compact line symbols drawn locally. No dependency on a particular OS font.
_PATHS = {
    "settings":"M4 6h7m5 0h4M4 12h2m5 0h9M4 18h9m5 0h2 M16 6a2.5 2.5 0 1 1-5 0a2.5 2.5 0 1 1 5 0 M11 12a2.5 2.5 0 1 1-5 0a2.5 2.5 0 1 1 5 0 M18 18a2.5 2.5 0 1 1-5 0a2.5 2.5 0 1 1 5 0",
    "chat":"M21 11c0 4.5-4 8-9 8l-3-.5L4 21l1.4-5C4 14.4 3 13 3 11a9 8 0 0 1 18 0Z M8 10h8m-8 3h5",
    "image":"M4 3h16v18H4Z M18 12a6 7 0 1 1-12 0a6 7 0 1 1 12 0Zm-6-3v6m-3-3h6",
    "seg":"M2 8l10-5 10 5-10 5Z M2 12l10 5 10-5M2 16l10 5 10-5",
    "mesh":"M12 2l9 5v10l-9 5-9-5V7Z M3 7l9 5 9-5m-9 5v10",
    "table":"M3 4h18v16H3ZM3 9h18M3 14h18M9 9v11",
    "marks":"M4 20 20 4M6 7l-2-2m12 14 2 2M7 17h-4v4h4ZM17 3h4v4h-4Z",
    "transform":"M2 12h20M12 2v20m-4-4 4 4 4-4M8 6l4-4 4 4M6 8l-4 4 4 4m12-8 4 4-4 4",
    "other":"M5 3h10l4 4v14H5Z M14 3v5h5M8 12h8M8 16h6",
}


def icon(kind, color="#6b7788"):
    key = {"labels":"seg", "dwi":"image", "fibers":"mesh", "sequence":"seg"}.get(kind, kind)
    path = _PATHS.get(key, _PATHS["other"])
    raw = (f'<svg width="48" height="48" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg">'
           f'<path d="{path}" stroke="{color}" stroke-width="1.65" fill="none" '
           'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    pixmap = qt.QPixmap()
    pixmap.loadFromData(qt.QByteArray(raw.encode()), "SVG")
    return qt.QIcon(pixmap)


def label(text="", role=""):
    item = qt.QLabel()
    item.setTextFormat(qt.Qt.PlainText)
    item.setObjectName(role)
    item.text = text
    item.wordWrap = True
    return item


def group(layout, margin=14):
    frame = qt.QFrame()
    frame.setObjectName("group")
    box = qt.QVBoxLayout(frame)
    box.setContentsMargins(margin, 7, margin, 7)
    box.setSpacing(0)
    layout.addWidget(frame)
    return box


def divider(layout):
    line = qt.QFrame()
    line.setObjectName("rule")
    line.setFixedHeight(1)
    layout.addWidget(line)


def row(layout, *widgets):
    if layout.count():
        divider(layout)
    line = qt.QHBoxLayout()
    line.setSpacing(9)
    line.setContentsMargins(0, 8, 0, 8)
    for widget in widgets:
        line.addWidget(widget, 1 if isinstance(widget, (qt.QLineEdit, qt.QComboBox)) else 0)
    layout.addLayout(line)
    return line


class Preferences:
    """Preserve the controller's widgets and signal handlers across page changes."""

    def __init__(self, owner, dialog):
        self.owner, self.dialog = owner, dialog
        self.translations = []
        dialog.setStyleSheet(STYLE)
        dialog.resize(762, 458)
        layout = qt.QHBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        side = qt.QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(179)
        layout.addWidget(side)
        rail = qt.QVBoxLayout(side)
        rail.setContentsMargins(12, 27, 12, 16)
        rail.setSpacing(3)
        self.nav = []
        tabs = (("通用", "General", "settings"), ("对话", "Conversation", "chat"))
        for i, (cn, en, glyph) in enumerate(tabs):
            button = qt.QPushButton()
            button.setProperty("nav", True)
            button.setAutoDefault(False)
            button.setCheckable(True)
            button.setIconSize(qt.QSize(19,19))
            button.connect("clicked(bool)", lambda checked, index=i: self.select(index))
            rail.addWidget(button)
            self.nav.append((button, glyph))
            self.translations.append((button, cn, en))
        rail.addStretch()
        self.stack = qt.QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.pages = []
        for cn, en, _ in tabs:
            page = qt.QWidget()
            col = qt.QVBoxLayout(page)
            col.setContentsMargins(25, 22, 25, 20)
            col.setSpacing(12)
            col.addWidget(self.caption(cn, en, "heading"))
            self.pages.append(col)
            self.stack.addWidget(page)
        general, chat = self.pages
        fields = group(general)
        owner.settings_profile_label.setWordWrap(True)
        owner.settings_profile_label.setTextFormat(qt.Qt.PlainText)
        row(fields, self.caption("服务商", "Provider"), owner.settings_profile_label).setStretch(1,1)
        row(fields, self.caption("模型", "Model"), owner.settings_model_edit, owner.settings_fetch_models_button)
        row(fields, self.caption("API 密钥", "API key"), owner.settings_api_key_edit)
        place = group(general)
        row(place, self.caption("工作区", "Workspace"), owner.settings_workspace_edit, owner.settings_workspace_choose_button)
        general.addWidget(owner.settings_status_label)
        general.addStretch()
        buttons = qt.QHBoxLayout()
        credits = getattr(owner, "settings_credits", None)
        if credits is not None:
            buttons.addWidget(credits, 1)
        else:
            buttons.addStretch()
        buttons.addWidget(owner.settings_save_button)
        general.addLayout(buttons)
        prefs = group(chat)
        row(prefs, self.caption("回复语言", "Reply language"), owner.settings_language_combo)
        row(prefs, self.caption("工作模式", "Work mode"), owner.settings_work_mode_combo)
        row(prefs, self.caption("上下文长度", "Context length"), owner.settings_context_combo)
        chat.addWidget(self.caption("以上选项自动保存，从下一条消息生效。较短的上下文会更早压缩历史对话。",
                                   "Changes apply to your next message. A shorter context summarizes earlier messages sooner.", "hint"))
        box = group(chat)
        row(box, owner.settings_vision_box).addStretch()
        if hasattr(owner, "settings_vision_note"):
            owner.settings_vision_note.setObjectName("hint")
            chat.addWidget(owner.settings_vision_note)
        chat.addStretch()
        self.select(0)

    def caption(self, cn, en, role=""):
        item = label("", role)
        if not role:
            item.setFixedWidth(106)
        self.translations.append((item,cn,en))
        return item

    def translate(self, zh):
        for item, cn, en in self.translations:
            item.setText(cn if zh else en)
        self.owner.settings_model_edit.lineEdit().setPlaceholderText("输入或选择模型" if zh else "Enter or choose a model")
        self.owner.settings_fetch_models_button.setToolTip("使用当前密钥获取模型，留空时使用已保存的密钥。" if zh else
                                                           "Use the entered API key or the saved key if blank.")

    def select(self, index):
        self.stack.currentIndex = index
        for i, (button, glyph) in enumerate(self.nav):
            button.setChecked(i == index)
            button.setIcon(icon(glyph, "#fff" if i == index else "#475161"))
