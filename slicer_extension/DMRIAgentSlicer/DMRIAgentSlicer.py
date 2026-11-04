import html
import json
import os
import queue
import time
import textwrap
import threading
from functools import partial
from pathlib import Path
from typing import Any, Optional

import ctk
import qt
import slicer
from slicer.ScriptedLoadableModule import (
    ScriptedLoadableModule,
    ScriptedLoadableModuleLogic,
    ScriptedLoadableModuleWidget,
)

from DMRIAgentLib.service_client import ServiceError
from DMRIAgentLib.service_integration import ServiceWidgetMixin, ServiceSlicerLogic
from DMRIAgentLib.runtime_bootstrap import peek_runtime_manager
from DMRIAgentLib.activity_summary import plan_review, tool_activity, tool_outcome, tool_review, review_html
from DMRIAgentLib.markdown_render import render_markdown_fragment
from DMRIAgentLib.chat_render import render_conversation
from DMRIAgentLib.question_card import QuestionCard, answer_summary
from DMRIAgentLib.scene_assets import (
    SceneAssetRegistry,
    collect_file_metadata,
    default_workspace_roots,
    detect_file_kind,
    infer_space,
)


UI_FONT_FAMILY = "Noto Sans CJK SC"
UI_FONT_STACK = (
    "'Helvetica Neue','Segoe UI','Noto Sans CJK SC','Noto Sans CJK JP','WenQuanYi Micro Hei',"
    "'Microsoft YaHei','DejaVu Sans',sans-serif"
)
MONO_FONT_STACK = (
    "'Noto Sans Mono CJK SC','Noto Sans Mono CJK JP',"
    "'DejaVu Sans Mono',monospace"
)


SCENE_NODE_CLASSES = [
    "vtkMRMLDiffusionWeightedVolumeNode",
    "vtkMRMLScalarVolumeNode",
    "vtkMRMLLabelMapVolumeNode",
    "vtkMRMLSegmentationNode",
    "vtkMRMLFiberBundleNode",
    "vtkMRMLModelNode",
    "vtkMRMLMarkupsFiducialNode",
    "vtkMRMLMarkupsCurveNode",
    "vtkMRMLMarkupsLineNode",
]

SUPPORTED_FILE_KINDS = {
    "scalar_volume",
    "diffusion_volume",
    "labelmap",
    "segmentation",
    "fiber_bundle",
    "model",
    "markups",
    "scene",
}

KIND_LABELS = {
    "scalar_volume": "Volume",
    "diffusion_volume": "DWI",
    "labelmap": "Label Map",
    "segmentation": "Segmentation",
    "fiber_bundle": "Fiber Bundle",
    "model": "3D Model",
    "markups": "Markups",
    "scene": "Scene",
    "folder": "Folder",
    "file": "File",
}

MAX_TREE_DEPTH = 5
MAX_TREE_ITEMS_PER_DIR = 150
CHAT_MINIMUM_HEIGHT = 300
CHAT_DEFAULT_HEIGHT = 600
MODULE_HELP_TEXT = (
    "A guided Slicer front-end for dMRI-Agent. Browse data, load files into the scene, "
    "review approvals, and run protocol-driven diffusion MRI workflows."
)
MODULE_ACKNOWLEDGEMENT_TEXT = (
    "Developed by Fan’s Lab. "
    "Main contributors: Wei Zhang, Chengjin Li, and Guanlin Huang."
)

class DMRIAgentSlicer(ScriptedLoadableModule):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent.title = "dMRI-Agent"
        self.parent.categories = ["Diffusion MRI"]
        self.parent.dependencies = []
        self.parent.contributors = ["Fan’s Lab", "Wei Zhang", "Chengjin Li", "Guanlin Huang"]
        self.parent.helpText = MODULE_HELP_TEXT
        self.parent.acknowledgementText = MODULE_ACKNOWLEDGEMENT_TEXT
        slicer.app.connect("aboutToQuit()", self._release_runtime)


    def _release_runtime(self):
        # The runtime manager only releases resources acquired by this Slicer
        # process; a compatible backend owned by another frontend is untouched.
        # Merely loading the module from the user's startup hook must not create
        # runtime state during Slicer shutdown if its widget was never opened.
        manager = peek_runtime_manager()
        if manager is not None:
            manager.stop()

class ChatWheelFilter(qt.QObject):
    def __init__(self, transcript, reflow, fit):
        super().__init__()
        self.transcript = transcript
        self.reflow = reflow
        self.fit = fit
        self.fit_viewport = None

    def eventFilter(self, watched, event):
        if watched == self.fit_viewport:
            if event.type() == qt.QEvent.Resize:
                self.fit()
            return False
        if event.type() == qt.QEvent.Resize and event.size().width() != event.oldSize().width():
            self.reflow()
        if event.type() != qt.QEvent.Wheel:
            return False
        scroll_bar = self.transcript.verticalScrollBar()
        angle = event.angleDelta().y()
        pixels = event.pixelDelta().y()
        step = scroll_bar.singleStep
        if callable(step):
            step = step()
        distance = pixels if pixels else angle * max(step * 3, 48) / 120
        value = scroll_bar.value
        if callable(value):
            value = value()
        scroll_bar.setValue(value - round(distance))
        event.accept()
        return True


class ChatResizeFilter(qt.QObject):
    """Resize Chat independently of the collapsed Files section's fixed height."""

    def __init__(self, chat, resize):
        super().__init__()
        self.chat = chat
        self.resize = resize
        self._start_y = None
        self._start_height = 0

    def eventFilter(self, handle, event):
        kind = event.type()
        if kind == qt.QEvent.MouseButtonPress and event.button() == qt.Qt.LeftButton:
            self._start_y = event.globalPos().y()
            self._start_height = int(self.chat.height)
            handle.setFocus()
            handle.grabMouse()
        elif kind == qt.QEvent.MouseMove and self._start_y is not None:
            self.resize(self._start_height + event.globalPos().y() - self._start_y)
        elif kind == qt.QEvent.MouseButtonRelease and self._start_y is not None:
            self.resize(self._start_height + event.globalPos().y() - self._start_y)
            self._start_y = None
            handle.releaseMouse()
        elif kind == qt.QEvent.UngrabMouse:
            self._start_y = None
            return False
        elif kind == qt.QEvent.KeyPress and event.key() in (qt.Qt.Key_Up, qt.Qt.Key_Down):
            self.resize(int(self.chat.height) + (20 if event.key() == qt.Qt.Key_Down else -20))
        else:
            return False
        event.accept()
        return True


class BaseAgentPanelWidget(ScriptedLoadableModuleWidget):
    def setup(self):
        super().setup()
        self.logic = DMRIAgentSlicerLogic()
        self.asset_registry = SceneAssetRegistry()
        self.recent_outputs: dict[str, dict[str, Any]] = {}
        self._pending_events = queue.Queue()
        self._session_generation = 0
        self._event_timer = qt.QTimer()
        self._event_timer.setInterval(100)
        self._event_timer.connect("timeout()", self._drain_pending_events)
        self._event_timer.start()
        self.pending_approval: Optional[dict[str, str]] = None
        self._resolved_question_ids: set[str] = set()
        self.transcript_entries: list[dict[str, Any]] = []
        self._tool_activity_by_call: dict[str, int] = {}
        self._reasoning_activity_index: Optional[int] = None
        self._tool_activity_labels: dict[str, str] = {}
        self._expanded_entries: set[int | str] = set()
        self._transcript_render_timer = qt.QTimer()
        self._transcript_render_timer.setSingleShot(True)
        self._transcript_render_timer.setInterval(100)
        self._transcript_render_timer.connect("timeout()", self.render_transcript)
        self._chat_fit_timer = qt.QTimer()
        self._chat_fit_timer.setSingleShot(True)
        self._chat_fit_timer.setInterval(0)
        self._chat_fit_timer.connect("timeout()", self._fit_initial_chat_height)
        self._transcript_scroll_pending = False
        self._transcript_follow_tail = True
        self._transcript_render_revision = 0
        self._transcript_paint_pending = False
        self._transcript_scroll_target = None
        self._transcript_layout_size = None
        self._transcript_updates_enabled = True
        self._last_transcript_html = None
        self.current_stream_index: Optional[int] = None
        self._last_event_at: float = 0.0
        self._last_event_kind = "No events yet"
        self._last_error_text = ""
        self._awaiting_response = False
        self._cancel_pending = False
        self._chat_requested_height = CHAT_DEFAULT_HEIGHT
        self._chat_height_dragged = False
        self._apply_styles()

        self.hero_card = self._build_hero()
        self.chat_launcher_card = self._build_chat_launcher_card()
        self.connection_card = self._build_connection_card()
        self.session_controls = self._build_session_controls()
        self.chat_card = self._build_chat_card()
        self._chat_wheel_filter = ChatWheelFilter(
            self.transcript, self._transcript_render_timer.start, self._chat_fit_timer.start,
        )
        for widget in (self.transcript, self.transcript.viewport()):
            widget.installEventFilter(self._chat_wheel_filter)
        self.workspace_card = self._build_workspace_card()
        self.help_card = self._build_help_card()
        self.chat_resize_handle = self._build_chat_resize_handle()
        slicer.app.connect("aboutToQuit()", self._remove_chat_event_filters)

        self.layout.addWidget(self.session_controls, 0)
        self.layout.addWidget(self.chat_card, 0)
        self.layout.addWidget(self.chat_resize_handle, 0)
        self.layout.addWidget(self.workspace_card, 0)
        self.layout.addWidget(self.help_card, 0)
        self.layout.addStretch(1)
        self.layout.setSpacing(6)
        self.layout.setSizeConstraint(qt.QLayout.SetMinimumSize)

        self._status_timer = qt.QTimer()
        self._status_timer.setInterval(3000)
        self._status_timer.connect("timeout()", self._refresh_runtime_status)
        self._status_timer.start()
        self._activity_frame = 0
        self._activity_timer = qt.QTimer()
        self._activity_timer.setInterval(350)
        self._activity_timer.connect("timeout()", self._tick_activity_indicator)
        self._activity_timer.start()

        self.start_button.connect("clicked(bool)", self.on_start_session)
        self.stop_button.connect("clicked(bool)", self.on_stop_session)
        self.reconnect_button.connect("clicked(bool)", self.on_reconnect_stream)
        self.send_button.connect("clicked(bool)", self.on_send_or_cancel)
        self.open_chat_button.connect("clicked(bool)", self.show_chat_window)
        self.approve_button.connect("clicked(bool)", partial(self.on_approval, True))
        self.reject_button.connect("clicked(bool)", partial(self.on_approval, False))
        self.auto_approve_box.connect("toggled(bool)", self._sync_auto_approve_from_toolbar)

        self.workspace_root_combo.connect("currentIndexChanged(int)", self.refresh_workspace_tree)
        self.choose_workspace_button.connect("clicked(bool)", self.on_choose_workspace)
        self.refresh_tree_button.connect("clicked(bool)", self.refresh_workspace_tree)
        self.workspace_search_edit.connect("textChanged(QString)", self._apply_workspace_filters)
        self.workspace_tree.connect(
            "itemSelectionChanged()", self.on_workspace_selection_changed
        )
        self.workspace_tree.connect(
            "itemDoubleClicked(QTreeWidgetItem*,int)", self.on_workspace_item_activated
        )
        self.load_file_button.connect("clicked(bool)", self.on_load_selected_file)
        self.insert_file_context_button.connect(
            "clicked(bool)", self.on_insert_selected_file_into_prompt
        )

        self.refresh_workspace_roots()
        self.refresh_workspace_tree()
        self.sync_scene_assets()
        self._set_connection_state(False)
        self._set_session_status("No active session", "#F2F4F7", "#344054", "#D0D5DD")
        self._set_stream_status("Idle", "#FEF3C7", "#92400E", "#FCD34D")
        self._render_runtime_status()
        self._set_approval_ui("No pending approval.", enabled=False)
        self.render_transcript()
        qt.QTimer.singleShot(150, self._refresh_runtime_status)
        qt.QTimer.singleShot(0, self._fit_initial_chat_height)

    def enter(self):
        if getattr(self, "_module_panel_state", None) is not None:
            return
        window = slicer.util.mainWindow()
        if window is None:
            return
        dock = slicer.util.findChild(window, "PanelDockWidget")
        panel = slicer.util.findChild(window, "ModulePanel")
        # Keep Slicer's original title widget (including docking controls) so
        # other modules retain exactly the panel appearance they had before.
        title = dock.titleBarWidget()
        compact_title = qt.QWidget(dock)
        compact_title.setObjectName("DMRIAgentCompactTitle")
        compact_title.setFixedHeight(0)
        self._module_panel_state = (dock, panel, title, panel.helpAndAcknowledgmentVisible, compact_title)
        dock.setTitleBarWidget(compact_title)
        panel.helpAndAcknowledgmentVisible = False
        self._chat_fit_timer.start()

    def exit(self):
        self._restore_module_panel()

    def _restore_module_panel(self):
        state = getattr(self, "_module_panel_state", None)
        self._module_panel_state = None
        if state is None:
            return
        dock, panel, title, help_visible, compact_title = state
        try:
            dock.setTitleBarWidget(title)
            panel.helpAndAcknowledgmentVisible = help_visible
            compact_title.deleteLater()
        except RuntimeError:
            pass  # The main window may already be gone during application shutdown.

    def cleanup(self):
        self._restore_module_panel()
        self._remove_chat_event_filters()
        if hasattr(self, "_transcript_render_revision"):
            self._transcript_render_revision += 1
            self._finish_transcript_paint()
        if hasattr(self, "_transcript_render_timer"):
            self._transcript_render_timer.stop()
        if hasattr(self, "_chat_fit_timer"):
            self._chat_fit_timer.stop()
        if hasattr(self, "_event_timer") and self._event_timer is not None:
            self._event_timer.stop()
        if hasattr(self, "_status_timer") and self._status_timer is not None:
            self._status_timer.stop()
        if hasattr(self, "_activity_timer") and self._activity_timer is not None:
            self._activity_timer.stop()
        self.logic.shutdown()

    def _remove_chat_event_filters(self):
        # PythonQt must not call Python event filters during interpreter teardown.
        wheel_filter = getattr(self, "_chat_wheel_filter", None)
        if wheel_filter is not None:
            if wheel_filter.fit_viewport is not None:
                try:
                    wheel_filter.fit_viewport.removeEventFilter(wheel_filter)
                except RuntimeError:
                    pass
            try:
                self.transcript.removeEventFilter(wheel_filter)
                self.transcript.viewport().removeEventFilter(wheel_filter)
            except RuntimeError:
                pass  # The owning Qt widget may already have been deleted.
            self._chat_wheel_filter = None
        resize_filter = getattr(self, "_chat_resize_filter", None)
        if resize_filter is not None:
            try:
                self.chat_resize_handle.removeEventFilter(resize_filter)
            except RuntimeError:
                pass
            self._chat_resize_filter = None

    def _apply_styles(self):
        self.parent.setStyleSheet("""
            QWidget { font-weight:400; }
            QPushButton {
              background:#2563EB; color:#FFFFFF; border:none;
              border-radius:6px; padding:6px 10px;
            }
            QPushButton:hover { background:#1D4ED8; }
            QPushButton:disabled { background:#263247; color:#94A3B8; }
            QPushButton#secondaryButton {
              background:transparent; color:#CBD5E1; border:1px solid #475569;
            }
            QPushButton#secondaryButton:hover { background:#243044; }
            QLineEdit, QPlainTextEdit, QTextBrowser, QTreeWidget {
              border:1px solid #CBD5E1; border-radius:6px;
              background:#FFFFFF; color:#1E293B; padding:6px;
            }
            QLabel#HeroTitle { font-size:20px; font-weight:600; }
            QLabel#HeroSubtitle, QLabel#MutedLabel { color:#94A3B8; font-size:12px; }
            QLabel#StatusBadge { border-radius:4px; padding:4px 6px; }
            QFrame#ChatHeightHandle {
              background:#475569; margin:3px 24px; border-radius:1px;
            }
            QFrame#ChatHeightHandle:hover { background:#60A5FA; }
            QFrame#ChatCardFrame {
              background:#111827; border:none; border-radius:8px;
            }
            QFrame#ChatCardFrame QLabel { color:#E2E8F0; }
            QFrame#ChatTranscriptFrame, QFrame#ChatComposerFrame,
            QFrame#ChatActivityFrame { background:transparent; border:none; }
            QFrame#ChatApprovalFrame {
              background:#1C2738; border:1px solid #B88B36; border-radius:6px;
            }
            QFrame#ChatApprovalFrame QLabel#ApprovalBanner {
              background:transparent; color:#FDE68A; border:none;
              padding:0; font-size:14px; font-weight:600;
            }
            QTextBrowser#ApprovalSummary {
              background:transparent; color:#E2E8F0; border:none; padding:0; font-size:13px;
            }
            QPlainTextEdit#ApprovalDetails {
              background:#0F172A; color:#CBD5E1; border:1px solid #334155;
              font-family:monospace;
            }
            QTextBrowser#ChatTranscriptView {
              background:transparent; color:#E2E8F0; border:none; padding:0; font-weight:400;
            }
            QPlainTextEdit#ChatPromptEdit {
              background:transparent; color:#E2E8F0; border:none; padding:6px;
              font-weight:400;
            }
            QFrame#ChatComposerShell {
              background:#182233; border:1px solid #475569; border-radius:8px;
            }
            QFrame#ChatComposerShell QPushButton {
              background:#2563EB; border:none; border-radius:6px; padding:0;
            }
            QFrame#ChatComposerShell QPushButton:hover { background:#3B82F6; }
            QFrame#ChatComposerShell QPushButton:disabled { background:#263247; }
            QLabel#ChatActivityLive, QLabel#ChatActivityText {
              color:#94A3B8; font-size:11px;
            }
            QTextBrowser#ChatTranscriptView QScrollBar:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar:vertical {
              background:transparent; width:6px; margin:0;
            }
            QTextBrowser#ChatTranscriptView QScrollBar::handle:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar::handle:vertical {
              background:#475569; min-height:24px; border-radius:3px;
            }
            QTextBrowser#ChatTranscriptView QScrollBar::add-line:vertical,
            QTextBrowser#ChatTranscriptView QScrollBar::sub-line:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar::add-line:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar::sub-line:vertical { height:0; }
            QTextBrowser#ChatTranscriptView QScrollBar::add-page:vertical,
            QTextBrowser#ChatTranscriptView QScrollBar::sub-page:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar::add-page:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar::sub-page:vertical { background:transparent; }
            QWidget#WorkspaceCard QPushButton {
              background:#243044; color:#E2E8F0; border:1px solid #475569;
            }
            QWidget#WorkspaceCard QPushButton:hover { background:#203D56; border-color:#60A5FA; }
            QWidget#WorkspaceCard QLineEdit, QWidget#WorkspaceCard QComboBox,
            QWidget#WorkspaceCard QTreeWidget, QWidget#WorkspaceCard QTextBrowser {
              background:#182233; color:#CBD5E1; border:1px solid #334155;
              border-radius:5px; padding:5px;
            }
            QWidget#WorkspaceCard QToolButton { color:#CBD5E1; border:none; background:transparent; }
            QWidget#WorkspaceCard QTreeWidget::item { padding:3px 0; }
            QWidget#WorkspaceCard QHeaderView::section {
              background:#243044; color:#CBD5E1; border:none; padding:5px;
            }
            QComboBox#ModelProfileCombo::drop-down:disabled,
            QComboBox#WorkspaceRootCombo::drop-down:disabled { border:none; width:0px; }
            QComboBox#ModelProfileCombo::down-arrow:disabled,
            QComboBox#WorkspaceRootCombo::down-arrow:disabled { image:none; width:0px; height:0px; }
        """)

    def _build_hero(self):
        frame = qt.QFrame()
        layout = qt.QVBoxLayout(frame)
        title = qt.QLabel("dMRI-Agent")
        title.setObjectName("HeroTitle")
        subtitle = qt.QLabel("Files, scene, chat.")
        subtitle.setWordWrap(True)
        subtitle.setObjectName("HeroSubtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)
        return frame

    def _build_session_controls(self):
        frame = qt.QFrame()
        frame.setObjectName("SessionControlsFrame")
        frame.setStyleSheet("""
            QFrame#SessionControlsFrame { background:#161E2B; border:none; border-radius:8px; }
            QFrame#SessionControlsFrame QLabel, QFrame#SessionControlsFrame QCheckBox { color:#CBD5E1; }
            QFrame#SessionControlsFrame QCheckBox::indicator { width:13px; height:13px;
              border:1px solid #64748B; border-radius:3px; background:#0F172A; }
            QFrame#SessionControlsFrame QCheckBox::indicator:checked { background:#0284C7; border-color:#38BDF8; }
            QComboBox#ModelProfileCombo { background:#0F172A; color:#E2E8F0; border:1px solid #475569;
              border-radius:5px; padding:4px 6px; }
        """)
        layout = qt.QVBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)
        self.model_controls_layout = qt.QHBoxLayout()
        self.model_controls_layout.setSpacing(8)
        self.llm_mode_combo = qt.QComboBox()
        self.llm_mode_combo.setObjectName("ModelProfileCombo")
        self.llm_mode_combo.setAccessibleName("Model")
        self.llm_mode_combo.setToolTip(
            "Switch models while idle to start a new chat. Model selection is locked while a task is running."
        )
        self.llm_mode_combo.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
        self.llm_mode_combo.setSizeAdjustPolicy(qt.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.llm_mode_combo.setMinimumContentsLength(8)
        self.model_controls_layout.addWidget(self.llm_mode_combo, 1)
        layout.addLayout(self.model_controls_layout)
        saved = str(slicer.app.userSettings().value("DMRIAgent/WorkMode", "single") or "single")
        self._work_mode = saved if saved in {"single", "multi"} else "single"
        settings = slicer.app.userSettings()
        self._vision_enabled = str(settings.value("DMRIAgent/VisionEnabled", True)).lower() not in {"0", "false", "off"}
        try:
            self._context_budget_tokens = int(settings.value("DMRIAgent/ContextBudgetTokens", 0))
        except (TypeError, ValueError):
            self._context_budget_tokens = 0
        if self._context_budget_tokens != 0 and not 32768 <= self._context_budget_tokens <= 2097152:
            self._context_budget_tokens = 0
        self.auto_approve_box.setToolTip("Automatically approve future operations in this chat.")
        self.model_controls_layout.addWidget(self.auto_approve_box)
        return frame

    def _on_work_mode_selected(self, mode):
        busy = self._awaiting_response or self.pending_approval is not None or self._cancel_pending
        if mode in {"single", "multi"} and not busy:
            self._work_mode = mode
            slicer.app.userSettings().setValue("DMRIAgent/WorkMode", mode)
        combo = getattr(self, "settings_work_mode_combo", None)
        if combo is not None:
            blocked = combo.blockSignals(True)
            combo.setCurrentIndex(combo.findData(self._work_mode))
            combo.blockSignals(blocked)

    def _on_vision_selected(self, enabled):
        busy = self._awaiting_response or self.pending_approval is not None or self._cancel_pending
        if not busy:
            self._vision_enabled = bool(enabled)
            slicer.app.userSettings().setValue("DMRIAgent/VisionEnabled", self._vision_enabled)
        box = getattr(self, "settings_vision_box", None)
        if box is not None:
            blocked = box.blockSignals(True)
            box.setChecked(self._vision_enabled)
            box.blockSignals(blocked)

    def _on_context_budget_selected(self, tokens):
        busy = self._awaiting_response or self.pending_approval is not None or self._cancel_pending
        if not busy and (tokens == 0 or 32768 <= tokens <= 2097152):
            self._context_budget_tokens = tokens
            slicer.app.userSettings().setValue("DMRIAgent/ContextBudgetTokens", tokens)
        combo = getattr(self, "settings_context_combo", None)
        if combo is not None:
            blocked = combo.blockSignals(True)
            combo.setCurrentIndex(combo.findData(self._context_budget_tokens))
            combo.blockSignals(blocked)

    def _build_chat_resize_handle(self):
        handle = qt.QFrame()
        handle.setObjectName("ChatHeightHandle")
        handle.setFixedHeight(8)
        handle.setCursor(qt.Qt.SizeVerCursor)
        handle.setFocusPolicy(qt.Qt.StrongFocus)
        handle.setAccessibleName("Resize Chat height")
        handle.setToolTip("Drag up/down to resize Chat, or focus here and use the arrow keys")
        self._chat_resize_filter = ChatResizeFilter(self.chat_card, self._set_chat_height)
        handle.installEventFilter(self._chat_resize_filter)
        return handle

    def _set_chat_height(self, height, user=True):
        self._chat_requested_height = max(CHAT_MINIMUM_HEIGHT, int(height))
        self._chat_height_dragged = self._chat_height_dragged or user
        self._apply_chat_height()

    def _apply_chat_height(self):
        layout = self.chat_card.layout()
        layout.invalidate()
        layout.activate()
        minimum = max(CHAT_MINIMUM_HEIGHT, int(layout.minimumSize().height()))
        self.chat_card.setFixedHeight(max(minimum, self._chat_requested_height))
        self.chat_card.updateGeometry()
        self.layout.invalidate()
        self.layout.activate()

    def _fit_initial_chat_height(self):
        if self._chat_height_dragged:
            return
        parent = self.chat_card.parentWidget()
        while parent is not None:
            if isinstance(parent, qt.QScrollArea):
                viewport = parent.viewport()
                wheel_filter = self._chat_wheel_filter
                if wheel_filter is not None and wheel_filter.fit_viewport != viewport:
                    if wheel_filter.fit_viewport is not None:
                        wheel_filter.fit_viewport.removeEventFilter(wheel_filter)
                    wheel_filter.fit_viewport = viewport
                    viewport.installEventFilter(wheel_filter)
                if self.workspace_card.collapsed:
                    self._files_header_height = int(self.workspace_card.height)
                if self.help_card.collapsed:
                    self._help_header_height = int(self.help_card.height)
                top = self.chat_card.mapTo(viewport, qt.QPoint(0, 0)).y() + parent.verticalScrollBar().value
                available = (int(viewport.height) - max(0, top)
                             - getattr(self, "_files_header_height", 28)
                             - getattr(self, "_help_header_height", 28) - 38)
                self._set_chat_height(available, user=False)
                return
            parent = parent.parentWidget()

    def _build_chat_launcher_card(self):
        box = qt.QGroupBox("Chat")
        layout = qt.QGridLayout(box)

        self.open_chat_button = qt.QPushButton("Open")
        self.open_chat_button.setObjectName("secondaryButton")
        layout.addWidget(self.open_chat_button, 0, 0)

        self.chat_launcher_summary_label = qt.QLabel("offline · no session · idle")
        self.chat_launcher_summary_label.setWordWrap(True)
        self.chat_launcher_summary_label.setObjectName("HeroSubtitle")
        layout.addWidget(self.chat_launcher_summary_label, 0, 1, 1, 2)

        return box

    def _build_chat_card(self):
        box = qt.QFrame()
        box.setObjectName("ChatCardFrame")
        box.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
        box.setFixedHeight(CHAT_DEFAULT_HEIGHT)
        layout = qt.QVBoxLayout(box)
        # _apply_chat_height owns the frame's bounds. SetMinimumSize would
        # overwrite its minimum during a later label/layout update and snap it
        # back to the content hint after the drag finishes.
        layout.setSizeConstraint(qt.QLayout.SetNoConstraint)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)
        self.conversation_card = self._build_conversation_card()
        self.activity_card = self._build_activity_card()
        self.approval_card = self._build_approval_card()
        self.question_card = QuestionCard(self.on_user_input_submit)
        self.prompt_card = self._build_prompt_card()
        layout.addWidget(self.conversation_card)
        layout.addWidget(self.activity_card)
        layout.addWidget(self.approval_card)
        layout.addWidget(self.question_card.widget)
        layout.addWidget(self.prompt_card)
        layout.setStretch(0, 1)
        return box

    def _build_connection_card(self):
        box = qt.QFrame()
        box.setObjectName("ChatToolbarFrame")
        layout = qt.QGridLayout(box)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(8)
        self.api_base_edit = qt.QLineEdit(
            os.environ.get("MRI_AGENT_API_BASE", "http://localhost:18080")
        )
        self.api_base_edit.setVisible(False)
        layout.addWidget(self.api_base_edit, 0, 0, 1, 1)

        self.start_button = qt.QPushButton("Start")
        self.stop_button = qt.QPushButton("Stop")
        self.reconnect_button = qt.QPushButton("Reconnect")
        self.stop_button.setObjectName("secondaryButton")
        self.reconnect_button.setObjectName("secondaryButton")
        self.auto_approve_box = qt.QCheckBox("Auto approve")
        self.stop_button.setEnabled(False)
        self.reconnect_button.setEnabled(False)
        layout.addWidget(self.start_button, 0, 0)
        layout.addWidget(self.stop_button, 0, 1)
        layout.addWidget(self.reconnect_button, 0, 2)

        self.connection_badge = qt.QLabel("Disconnected")
        self.connection_badge.setObjectName("StatusBadge")
        self.session_badge = qt.QLabel("No active session")
        self.session_badge.setObjectName("StatusBadge")
        self.stream_badge = qt.QLabel("Idle")
        self.stream_badge.setObjectName("StatusBadge")
        self.session_label = qt.QLabel("No session")
        self.session_label.setWordWrap(True)
        self.runtime_label = qt.QLabel("Bridge unavailable.")
        self.runtime_label.setWordWrap(True)
        layout.addWidget(self.connection_badge, 1, 0)
        layout.addWidget(self.session_badge, 1, 1)
        layout.addWidget(self.stream_badge, 1, 2)
        layout.addWidget(self.session_label, 2, 0, 1, 5)
        layout.addWidget(self.runtime_label, 3, 0, 1, 5)
        return box

    def _scroll_to_widget(self, target):
        if target is None:
            return
        parent = target.parentWidget()
        while parent is not None:
            if isinstance(parent, qt.QScrollArea):
                parent.ensureWidgetVisible(target, 0, 24)
                return
            parent = parent.parentWidget()
        try:
            target.setFocus()
        except Exception:
            pass

    def _build_help_card(self):
        box = ctk.ctkCollapsibleButton()
        box.setText("Help && Acknowledgement")
        box.setObjectName("AgentHelpCard")
        layout = qt.QVBoxLayout(box)
        layout.setContentsMargins(10, 18, 10, 10)
        for text in (MODULE_HELP_TEXT, MODULE_ACKNOWLEDGEMENT_TEXT):
            label = qt.QLabel(text)
            label.setWordWrap(True)
            label.setTextInteractionFlags(qt.Qt.TextSelectableByMouse)
            layout.addWidget(label)
        box.collapsed = True
        return box

    def _build_workspace_card(self):
        box = ctk.ctkCollapsibleButton()
        box.setText("Files")
        box.setObjectName("WorkspaceCard")
        layout = qt.QGridLayout(box)
        layout.setContentsMargins(10, 18, 10, 10)
        layout.setHorizontalSpacing(6)
        layout.setVerticalSpacing(8)

        self.workspace_root_combo = qt.QComboBox()
        self.workspace_root_combo.setObjectName("WorkspaceRootCombo")
        self.workspace_root_combo.setToolTip("Use Folder… to change the workspace folder.")
        self.workspace_root_combo.setAccessibleName("Workspace folder")
        self.workspace_root_combo.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
        self.workspace_root_combo.setSizeAdjustPolicy(qt.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.workspace_root_combo.setMinimumContentsLength(8)
        self.choose_workspace_button = qt.QPushButton("Folder…")
        self.choose_workspace_button.setObjectName("secondaryButton")
        self.choose_workspace_button.setToolTip(
            "Change the workspace used by Files and Settings. Changing it starts a new chat and keeps the scene and draft."
        )
        self.refresh_tree_button = qt.QPushButton("Refresh")
        self.refresh_tree_button.setObjectName("secondaryButton")
        root_row = qt.QHBoxLayout()
        root_row.setSpacing(6)
        root_row.addWidget(self.workspace_root_combo, 1)
        root_row.addWidget(self.choose_workspace_button)
        layout.addLayout(root_row, 0, 0, 1, 3)
        layout.addWidget(self.refresh_tree_button, 0, 3)

        self.workspace_search_edit = qt.QLineEdit()
        self.workspace_search_edit.setPlaceholderText(
            "Filter files"
        )
        self.workspace_search_edit.setAccessibleName("Filter files")
        layout.addWidget(self.workspace_search_edit, 1, 0, 1, 4)

        self.workspace_summary_label = qt.QLabel()
        self.workspace_summary_label.setWordWrap(True)
        self.workspace_summary_label.setObjectName("MutedLabel")
        layout.addWidget(self.workspace_summary_label, 2, 0, 1, 4)

        self.workspace_tree = qt.QTreeWidget()
        self.workspace_tree.setColumnCount(5)
        self.workspace_tree.setHeaderLabels(["Name", "Type", "Subject", "Space", "Status"])
        self.workspace_tree.setMinimumHeight(220)
        self.workspace_tree.header().setStretchLastSection(False)
        self.workspace_tree.header().setSectionResizeMode(0, qt.QHeaderView.Interactive)
        self.workspace_tree.setColumnWidth(0, 180)
        for column in (1, 2, 3, 4):
            self.workspace_tree.header().setSectionResizeMode(
                column, qt.QHeaderView.ResizeToContents
            )
        layout.addWidget(self.workspace_tree, 3, 0, 1, 4)

        self.file_metadata = qt.QTextBrowser()
        self.file_metadata.setMaximumHeight(140)
        self.file_details_button = qt.QToolButton()
        self.file_details_button.setText("Selected file details")
        self.file_details_button.setCheckable(True)
        self.file_details_button.setChecked(False)
        self.file_details_button.setArrowType(qt.Qt.RightArrow)
        self.file_details_button.setToolButtonStyle(qt.Qt.ToolButtonTextBesideIcon)
        self.file_details_button.connect("toggled(bool)", self._toggle_file_details)
        layout.addWidget(self.file_details_button, 4, 0, 1, 4)
        layout.addWidget(self.file_metadata, 5, 0, 1, 4)
        self.file_metadata.setVisible(False)

        file_button_row = qt.QHBoxLayout()
        self.load_file_button = qt.QPushButton("Load")
        self.insert_file_context_button = qt.QPushButton("Use in chat")
        self.insert_file_context_button.setObjectName("secondaryButton")
        file_button_row.addWidget(self.load_file_button)
        file_button_row.addWidget(self.insert_file_context_button)
        layout.addLayout(file_button_row, 6, 0, 1, 4)
        box.collapsed = True
        return box

    def _build_conversation_card(self):
        box = qt.QFrame()
        box.setObjectName("ChatTranscriptFrame")
        box.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Expanding)
        layout = qt.QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        self.transcript = qt.QTextBrowser()
        self.transcript.setObjectName("ChatTranscriptView")
        # Reserve the thin scrollbar so replacing HTML cannot change the text
        # width twice while Qt hides and restores an automatic scrollbar.
        self.transcript.setVerticalScrollBarPolicy(qt.Qt.ScrollBarAlwaysOn)
        # Keep file paths and code inside the viewport during streamed reflow.
        # QTextBrowser renders Qt rich text; browser-only table CSS is insufficient.
        self.transcript.setLineWrapMode(qt.QTextEdit.WidgetWidth)
        self.transcript.setWordWrapMode(qt.QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.transcript.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarAlwaysOff)
        scroll_bar = self.transcript.verticalScrollBar()
        scroll_bar.connect("rangeChanged(int,int)", self._on_transcript_scroll_range_changed)
        scroll_bar.connect("valueChanged(int)", self._on_transcript_scroll_value_changed)
        transcript_font = qt.QFont()
        transcript_font.setFamily(UI_FONT_FAMILY)
        transcript_font.setPointSize(10)
        transcript_font.setWeight(qt.QFont.Normal)
        self.transcript.setFont(transcript_font)
        self.transcript.document.setDocumentMargin(4)
        self.transcript.setOpenExternalLinks(False)
        self.transcript.setOpenLinks(False)
        self.transcript.connect("anchorClicked(QUrl)", self._on_transcript_link_clicked)
        self.transcript.setPlaceholderText(
            "Conversation will appear here."
        )
        self.transcript.setMinimumHeight(160)
        self.transcript.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Expanding)
        layout.addWidget(self.transcript)
        return box

    def _build_activity_card(self):
        box = qt.QFrame()
        box.setObjectName("ChatActivityFrame")
        box.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
        layout = qt.QHBoxLayout(box)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(8)
        self.activity_live_label = qt.QLabel("●")
        self.activity_live_label.setObjectName("ChatActivityLive")
        self.activity_text_label = qt.QLabel("Ready")
        self.activity_text_label.setObjectName("ChatActivityText")
        self.activity_text_label.setWordWrap(True)
        layout.addWidget(self.activity_live_label, 0)
        layout.addWidget(self.activity_text_label, 1)
        return box

    def _build_approval_card(self):
        box = qt.QFrame()
        box.setObjectName("ChatApprovalFrame")
        box.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Minimum)
        layout = qt.QVBoxLayout(box)
        layout.setSizeConstraint(qt.QLayout.SetMinimumSize)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        self.approval_label = qt.QLabel()
        self.approval_label.setObjectName("ApprovalBanner")
        self.approval_label.setWordWrap(True)
        layout.addWidget(self.approval_label)
        self.approval_summary_label = qt.QTextBrowser()
        self.approval_summary_label.setObjectName("ApprovalSummary")
        self.approval_summary_label.setMinimumHeight(200)
        self.approval_summary_label.setMaximumHeight(280)
        self.approval_summary_label.setOpenLinks(False)
        self.approval_summary_label.setLineWrapMode(qt.QTextEdit.WidgetWidth)
        self.approval_summary_label.setWordWrapMode(qt.QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.approval_summary_label.setTextInteractionFlags(qt.Qt.TextSelectableByMouse)
        layout.addWidget(self.approval_summary_label)
        self.approval_details_button = qt.QPushButton("View technical details")
        self.approval_details_button.setObjectName("secondaryButton")
        self.approval_details_button.setCheckable(True)
        self.approval_details_button.connect("toggled(bool)", self._toggle_approval_details)
        layout.addWidget(self.approval_details_button)
        self.approval_details_edit = qt.QPlainTextEdit()
        self.approval_details_edit.setObjectName("ApprovalDetails")
        self.approval_details_edit.setReadOnly(True)
        self.approval_details_edit.setFixedHeight(180)
        self.approval_details_edit.setVisible(False)
        layout.addWidget(self.approval_details_edit)
        note = qt.QLabel("Allow applies only to this operation. Auto approve above controls future requests.")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = qt.QHBoxLayout()
        self.approve_button = qt.QPushButton("Allow this operation")
        self.reject_button = qt.QPushButton("Decline")
        self.reject_button.setObjectName("secondaryButton")
        buttons.addWidget(self.reject_button)
        buttons.addStretch(1)
        buttons.addWidget(self.approve_button)
        layout.addLayout(buttons)
        return box

    def _build_prompt_card(self):
        box = qt.QFrame()
        box.setObjectName("ChatComposerFrame")
        layout = qt.QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        shell = qt.QFrame()
        shell.setObjectName("ChatComposerShell")
        shell_layout = qt.QHBoxLayout(shell)
        shell_layout.setContentsMargins(2, 2, 8, 6)
        shell_layout.setSpacing(6)
        self.prompt_edit = qt.QPlainTextEdit()
        self.prompt_edit.setObjectName("ChatPromptEdit")
        prompt_font = qt.QFont()
        prompt_font.setFamily(UI_FONT_FAMILY)
        prompt_font.setPointSize(10)
        prompt_font.setWeight(qt.QFont.Normal)
        self.prompt_edit.setFont(prompt_font)
        self.prompt_edit.setFixedHeight(52)
        self.prompt_edit.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
        self.prompt_edit.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarAlwaysOff)
        self.prompt_edit.connect("textChanged()", self._resize_prompt)
        self.prompt_edit.document().documentLayout().connect("documentSizeChanged(QSizeF)", self._resize_prompt)
        self.prompt_edit.setPlaceholderText(
            "Ask dMRI-Agent"
        )
        shell_layout.addWidget(self.prompt_edit, 1)
        self.send_button = qt.QPushButton("")
        self.send_button.setEnabled(True)
        self.send_button.setCursor(qt.Qt.PointingHandCursor)
        self.send_button.setFixedSize(30, 30)
        self.send_button.setToolTip("Send")
        self.send_button.setIcon(self._create_send_icon())
        self.send_button.setIconSize(qt.QSize(20, 20))
        self.send_button.setAccessibleName("Send message")
        shell_layout.addWidget(self.send_button, 0, qt.Qt.AlignRight | qt.Qt.AlignBottom)
        layout.addWidget(shell)
        return box

    def _resize_prompt(self, *_args):
        # QPlainTextDocumentLayout reports visual line count, including wraps.
        lines = self.prompt_edit.document().documentLayout().documentSize().height()
        height = max(52, min(132, round(lines * self.prompt_edit.fontMetrics().lineSpacing() + 20)))
        if int(self.prompt_edit.height) != height:
            self.prompt_edit.setFixedHeight(height)
            if hasattr(self, "chat_card"):
                self._apply_chat_height()

    def _create_send_icon(self):
        size = 24
        pixmap = qt.QPixmap(size * 2, size * 2)
        pixmap.setDevicePixelRatio(2.0)
        pixmap.fill(qt.Qt.transparent)
        painter = qt.QPainter(pixmap)
        painter.setRenderHint(qt.QPainter.Antialiasing, True)
        pen = qt.QPen(qt.QColor("#FFFFFF"))
        pen.setWidthF(1.8)
        pen.setCapStyle(qt.Qt.RoundCap)
        pen.setJoinStyle(qt.Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(qt.QPointF(12.0, 18.0), qt.QPointF(12.0, 6.0))
        painter.drawLine(qt.QPointF(6.0, 12.0), qt.QPointF(12.0, 6.0))
        painter.drawLine(qt.QPointF(18.0, 12.0), qt.QPointF(12.0, 6.0))
        painter.end()
        return qt.QIcon(pixmap)

    def _create_stop_icon(self):
        pixmap = qt.QPixmap(48, 48)
        pixmap.setDevicePixelRatio(2.0)
        pixmap.fill(qt.Qt.transparent)
        painter = qt.QPainter(pixmap)
        painter.setRenderHint(qt.QPainter.Antialiasing, True)
        painter.setPen(qt.Qt.NoPen)
        painter.setBrush(qt.QColor("#FFFFFF"))
        painter.drawRoundedRect(qt.QRectF(5.0, 5.0, 14.0, 14.0), 2.0, 2.0)
        painter.end()
        return qt.QIcon(pixmap)

    def _create_settings_icon(self):
        pixmap = qt.QPixmap(48, 48)
        pixmap.setDevicePixelRatio(2.0)
        pixmap.fill(qt.Qt.transparent)
        painter = qt.QPainter(pixmap)
        painter.setRenderHint(qt.QPainter.Antialiasing, True)
        pen = qt.QPen(qt.QColor("#CBD5E1"))
        pen.setWidthF(1.6)
        pen.setCapStyle(qt.Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(qt.QColor("#161E2B"))
        for y, x in ((6, 9), (12, 16), (18, 8)):
            painter.drawLine(qt.QPointF(4, y), qt.QPointF(20, y))
            painter.drawEllipse(qt.QPointF(x, y), 2.2, 2.2)
        painter.end()
        return qt.QIcon(pixmap)

    def _update_composer_action(self):
        busy = self.logic.session is not None and (
            self._awaiting_response or self.pending_approval is not None
        )
        self.llm_mode_combo.setEnabled(not busy and not self._cancel_pending)
        for name in ("settings_work_mode_combo", "settings_vision_box", "settings_context_combo"):
            control = getattr(self, name, None)
            if control is not None:
                control.setEnabled(not busy and not self._cancel_pending)
        action = "stop" if busy else "send"
        if getattr(self, "_composer_action", None) != action:
            self._composer_action = action
            self.send_button.setIcon(
                self._create_stop_icon() if busy else self._create_send_icon()
            )
            self.send_button.setToolTip("Stop current task" if busy else "Send")
            self.send_button.setAccessibleName(
                "Stop current task" if busy else "Send message"
            )
        self.send_button.setEnabled(
            self.connection_badge.text == "Bridge reachable" and not self._cancel_pending
        )


    def show_chat_window(self, _checked: bool = False, focus_prompt: bool = False):
        self._scroll_to_widget(self.prompt_card)
        if focus_prompt:
            self.prompt_edit.setFocus()

    def _update_chat_launcher_summary(self):
        bridge = self.connection_badge.text.lower() if hasattr(self, "connection_badge") else "bridge unreachable"
        session = self.session_badge.text if hasattr(self, "session_badge") else "No active session"
        stream = self.stream_badge.text if hasattr(self, "stream_badge") else "Idle"
        bridge_label = "online" if "reachable" in bridge and "unreachable" not in bridge else "offline"
        if hasattr(self, "chat_launcher_summary_label"):
            self.chat_launcher_summary_label.text = f"{bridge_label} · {session.lower()} · {stream.lower()}"

    def _set_connection_state(self, bridge_reachable: bool):
        session_active = self.logic.session is not None
        if bridge_reachable:
            self.connection_badge.text = "Bridge reachable"
            self.connection_badge.setStyleSheet(
                "background:#ECFDF3;color:#065F46;border:1px solid #86EFAC;"
            )
        else:
            self.connection_badge.text = "Bridge unreachable"
            self.connection_badge.setStyleSheet(
                "background:#FEF3F2;color:#7A271A;border:1px solid #FECACA;"
            )
        self.start_button.setEnabled(bridge_reachable and not session_active)
        self.stop_button.setEnabled(session_active)
        self.reconnect_button.setEnabled(bridge_reachable and session_active)
        self._update_composer_action()
        self._update_chat_launcher_summary()

    def _set_session_status(self, text: str, bg: str, fg: str, border: str):
        self.session_badge.text = text
        self.session_badge.setStyleSheet(
            f"background:{bg};color:{fg};border:1px solid {border};"
        )
        self._update_chat_launcher_summary()

    def _set_stream_status(self, text: str, bg: str, fg: str, border: str):
        self.stream_badge.text = text
        self.stream_badge.setStyleSheet(
            f"background:{bg};color:{fg};border:1px solid {border};"
        )
        self._update_chat_launcher_summary()

    def _format_last_event_age(self) -> str:
        if self._last_event_at <= 0:
            return "never"
        return f"{max(0, int(time.time() - self._last_event_at))}s ago"

    def _render_runtime_status(self):
        parts = [
            f"Last event: {self._last_event_kind}",
            f"Last event {self._format_last_event_age()}",
        ]
        if self._last_error_text:
            parts.append(f"Last error: {self._last_error_text}")
        self.runtime_label.text = " | ".join(parts)
        self._render_chat_activity()

    def _tick_activity_indicator(self):
        self._activity_frame = (self._activity_frame + 1) % 4
        self._render_chat_activity()

    def _render_chat_activity(self):
        if not hasattr(self, "activity_live_label"):
            return
        self._update_composer_action()
        dots = "." * self._activity_frame
        color = "#94A3B8"
        if self._cancel_pending:
            status = "Stopping…"
        elif self.question_card.request is not None:
            status, color = "Waiting for your answer", "#FBBF24"
        elif self.pending_approval is not None:
            status, color = "Approval needed", "#FBBF24"
        elif self._last_error_text:
            status, color = "Needs attention", "#FCA5A5"
        elif not getattr(self, "_service_ready", True):
            status = getattr(self, "_service_status_text", "Starting service…")
        elif not getattr(self, "_model_ready", True):
            status, color = "Configure this model in Settings", "#FBBF24"
        elif self.connection_badge.text != "Bridge reachable":
            status = "Reconnecting…" if self.logic.session is not None else "Offline"
        elif self.current_stream_index is not None:
            status, color = f"Replying{dots}", "#93C5FD"
        elif self._awaiting_response:
            status, color = f"Working{dots}", "#93C5FD"
        else:
            status = "Ready"
        self.activity_live_label.text = "○" if status == "Offline" else "●"
        self.activity_live_label.setStyleSheet(f"color:{color};font-size:10px;")
        self.activity_text_label.text = status
        self.activity_text_label.setToolTip(self._last_error_text or status)
        self.activity_text_label.setStyleSheet(f"color:{color};font-size:11px;font-weight:400;")

    def _refresh_runtime_status(self):
        bridge_ok = False
        bridge_error = ""
        try:
            health = self.logic.health(self.api_base_edit.text.strip())
            bridge_ok = bool(health.get("ok"))
        except ServiceError as exc:
            bridge_error = str(exc)

        self._set_connection_state(bridge_ok)
        if not bridge_ok:
            self._set_session_status("Unknown", "#FEF3F2", "#7A271A", "#FECACA")
            self._set_stream_status("Disconnected", "#FEF3F2", "#7A271A", "#FECACA")
            self.runtime_label.text = (
                f"Offline · last event {self._format_last_event_age()} · "
                f"{bridge_error or 'no response'}"
            )
            return

        if self.logic.session is None:
            self._set_session_status("No active session", "#FEF3C7", "#92400E", "#FCD34D")
            self._set_stream_status("Idle", "#FEF3C7", "#92400E", "#FCD34D")
            self.session_label.text = "No session"
            self.runtime_label.text = (
                f"Ready · last event {self._format_last_event_age()}"
            )
            return

        try:
            status = self.logic.session_status()
        except ServiceError as exc:
            self._set_session_status("Session not found", "#FEF3F2", "#7A271A", "#FECACA")
            self._set_stream_status("Disconnected", "#FEF3F2", "#7A271A", "#FECACA")
            self.session_label.text = (
                f"Session {self.logic.session.session_id} · stale"
            )
            self.runtime_label.text = (
                f"Session missing · last event {self._format_last_event_age()} · reconnect or restart"
            )
            return

        alive = bool(status.get("alive"))
        pending = status.get("pending_user_input")
        if pending and status.get("phase") in {"awaiting_input", "resolving_input"}:
            self._show_user_question(pending)
            if status.get("phase") == "resolving_input":
                self.question_card.set_submitted(True)
        elif self.question_card.request is not None:
            self._clear_user_question()
        subscribers = status.get("subscriberCount", 0)
        pid = status.get("pid", "—")
        workspace = status.get("workspace", self.logic.session.workspace)
        age_text = self._format_last_event_age()
        if alive:
            self._set_session_status("Active", "#ECFDF3", "#065F46", "#86EFAC")
        else:
            self._set_session_status("Exited", "#FEF3F2", "#7A271A", "#FECACA")
        self.session_label.text = (
            f"Session {status.get('sessionId', self.logic.session.session_id)} · "
            f"PID {pid} · sub {subscribers}"
        )
        if not alive:
            self._set_stream_status("Stopped", "#FEF3F2", "#7A271A", "#FECACA")
            self.runtime_label.text = (
                f"Backend exited · last event {age_text}"
            )
            self._awaiting_response = False
            return

        if self.pending_approval is not None:
            self._set_stream_status("Waiting", "#FEF3C7", "#92400E", "#FCD34D")
            self.runtime_label.text = (
                f"Waiting for {self.pending_approval['type']} approval · {age_text}"
            )
            return

        if self.question_card.request is not None:
            self.runtime_label.text = f"Waiting for your answer · {age_text}"
            return

        if subscribers <= 0:
            self._set_stream_status("Stale", "#FEF3C7", "#92400E", "#FCD34D")
            self.runtime_label.text = (
                f"Alive but stream stale · {age_text}"
            )
            return

        if self._awaiting_response:
            if self._last_event_at > 0 and (time.time() - self._last_event_at) > 15:
                self._set_stream_status("Stale", "#FEF3C7", "#92400E", "#FCD34D")
                self.runtime_label.text = (
                    f"Alive but stream stale · {age_text}"
                )
            else:
                self._set_stream_status("Streaming", "#ECFDF3", "#065F46", "#86EFAC")
                self.runtime_label.text = (
                    f"Streaming · {age_text}"
                )
            return

        self._set_stream_status("Ready", "#ECFDF3", "#065F46", "#86EFAC")
        self.runtime_label.text = f"Ready · {age_text}"

    def on_start_session(self):
        self._session_generation += 1
        generation = self._session_generation
        try:
            session_info = self.logic.start_session(
                self.api_base_edit.text.strip(),
                lambda payload: self._dispatch_event(payload, generation),
                lambda exc: self._dispatch_error(exc, generation),
                llm_mode=str(self.llm_mode_combo.itemData(self.llm_mode_combo.currentIndex) or "remote"),
                work_mode=self._work_mode,
                vision_enabled=self._vision_enabled,
                context_budget_tokens=self._context_budget_tokens,
            )
            self.logic.set_auto_approve(bool(self.auto_approve_box.checked))
        except ServiceError as exc:
            slicer.util.errorDisplay(str(exc))
            return False
        self._awaiting_response = False
        self._cancel_pending = False
        self._set_connection_state(True)
        self.session_label.text = f"Session {session_info.session_id} · {session_info.mode}"
        self._set_session_status("Starting", "#EEF2FF", "#312E81", "#C7D2FE")
        self._set_stream_status("Connecting", "#EEF2FF", "#312E81", "#C7D2FE")
        self._last_error_text = ""
        self._last_event_kind = "Session created"
        self._last_event_at = time.time()
        self._render_runtime_status()
        self.render_transcript()
        return True

    def on_stop_session(self):
        self._session_generation += 1
        self.logic.shutdown()
        self.pending_approval = None
        self._clear_user_question()
        self._resolved_question_ids.clear()
        self.current_stream_index = None
        self._awaiting_response = False
        self._cancel_pending = False
        self._set_connection_state(True)
        self.session_label.text = "No session"
        self._set_session_status("Stopped", "#F2F4F7", "#344054", "#D0D5DD")
        self._set_stream_status("Idle", "#FEF3C7", "#92400E", "#FCD34D")
        self._last_event_kind = "Session stopped"
        self._last_event_at = time.time()
        self._render_runtime_status()
        self._set_approval_ui("No pending approval.", enabled=False)
        self.render_transcript()

    def _reset_chat(self):
        self.on_stop_session()
        self._transcript_render_timer.stop()
        self.transcript_entries.clear()
        self._tool_activity_by_call.clear()
        self._tool_activity_labels.clear()
        self._expanded_entries.clear()
        self._reasoning_activity_index = None
        self._transcript_scroll_pending = False
        self._transcript_render_revision += 1
        self._last_error_text = ""
        self._last_event_kind = "New chat"
        self._last_event_at = time.time()
        while not self._pending_events.empty():
            try:
                self._pending_events.get_nowait()
            except queue.Empty:
                break
        self.render_transcript()
        self._refresh_runtime_status()
        self.prompt_edit.setFocus()

    def on_reconnect_stream(self):
        try:
            generation = self._session_generation
            self.logic.reconnect_stream(
                lambda payload: self._dispatch_event(payload, generation),
                lambda exc: self._dispatch_error(exc, generation),
            )
        except ServiceError as exc:
            slicer.util.errorDisplay(str(exc))
            self._last_error_text = str(exc)
            self._render_runtime_status()
            return
        self._last_event_kind = "Stream reconnected"
        self._last_event_at = time.time()
        self._last_error_text = ""
        self._set_stream_status("Reconnected", "#EEF2FF", "#312E81", "#C7D2FE")
        self._render_runtime_status()
        self.render_transcript()

    def on_send_or_cancel(self):
        if self._awaiting_response or self.pending_approval is not None:
            self.on_cancel_turn()
        else:
            self.on_send_message()

    def on_cancel_turn(self):
        if self._cancel_pending or self.logic.session is None:
            return
        try:
            self.logic.cancel_turn()
        except ServiceError as exc:
            slicer.util.errorDisplay(str(exc))
            return
        self._cancel_pending = True
        if self.pending_approval is not None:
            self._set_approval_ui("Stopping current task...", enabled=False)
        self._last_event_kind = "cancel requested"
        self._last_event_at = time.time()
        self._render_runtime_status()

    def on_send_message(self):
        if self._cancel_pending or self._awaiting_response or self.pending_approval is not None:
            return
        text = self.prompt_edit.toPlainText().strip()
        if not text:
            return
        if self._try_handle_text_approval(text):
            self.prompt_edit.setPlainText("")
            return
        if self.logic.session is None:
            if not self.on_start_session():
                return
        try:
            self.logic.send_message(text, work_mode=self._work_mode,
                                    vision_enabled=self._vision_enabled,
                                    context_budget_tokens=self._context_budget_tokens)
        except ServiceError as exc:
            slicer.util.errorDisplay(str(exc))
            return
        self._awaiting_response = True
        self._last_event_kind = "message sent"
        self._last_event_at = time.time()
        self._set_stream_status("Streaming", "#ECFDF3", "#065F46", "#86EFAC")
        self._render_runtime_status()
        self.add_entry("ME", text)
        self.prompt_edit.setPlainText("")

    def on_approval(self, approved: bool, *_signal_args):
        if not self.pending_approval:
            return
        try:
            self.logic.respond_to_approval(self.pending_approval, approved)
        except ServiceError as exc:
            slicer.util.errorDisplay(str(exc))
            return
        decision = "approved" if approved else "rejected"
        self.add_entry(
            "SYSTEM",
            f"{self.pending_approval['type'].capitalize()} '{self.pending_approval['label']}' {decision}.",
        )
        self.pending_approval = None
        self._awaiting_response = bool(approved)
        self._last_event_kind = f"approval {decision}"
        self._last_event_at = time.time()
        if approved:
            self._set_stream_status("Streaming", "#ECFDF3", "#065F46", "#86EFAC")
        else:
            self._set_stream_status("Ready", "#ECFDF3", "#065F46", "#86EFAC")
        self._render_runtime_status()
        self._set_approval_ui("No pending approval.", enabled=False)

    def on_approve_with_auto(self):
        if not self.pending_approval:
            return
        self.auto_approve_box.setChecked(True)
        self.on_approval(True)

    def _try_handle_text_approval(self, text: str) -> bool:
        if not self.pending_approval:
            return False
        command = text.strip().lower()
        if command in {"y", "yes", "approve"}:
            self.on_approval(True)
            return True
        if command in {"n", "no", "reject"}:
            self.on_approval(False)
            return True
        if command in {"a", "auto", "yes-auto", "approve-auto", "auto-approve"}:
            self.on_approve_with_auto()
            return True
        return False

    def _sync_auto_approve_from_toolbar(self, checked: bool):
        self.add_entry("SYSTEM", "Auto approve enabled for this session." if checked else "Auto approve disabled.")
        if self.logic.session is not None:
            try:
                self.logic.set_auto_approve(checked)
            except ServiceError as exc:
                self._last_error_text = str(exc)
                self.add_entry("ERROR", str(exc))
                return
        if checked and self.pending_approval is not None:
            self.on_approval(True)
        self._render_chat_activity()

    def on_choose_workspace(self, *_args):
        if self._awaiting_response or self.pending_approval is not None:
            slicer.util.infoDisplay("Stop the current task before changing workspace.")
            return
        path = qt.QFileDialog.getExistingDirectory(
            slicer.util.mainWindow(), "Choose workspace", self._selected_workspace_root()
        )
        if path:
            try:
                self._apply_workspace_folder(path)
            except (OSError, ValueError) as exc:
                slicer.util.errorDisplay(str(exc))

    def _apply_workspace_folder(self, path):
        workspace = Path(path).expanduser().resolve(strict=True)
        if not workspace.is_dir() or workspace == Path(workspace.anchor):
            raise ValueError("Choose a workspace folder other than the filesystem root.")
        os.environ["MRI_AGENT_WORKSPACE"] = str(workspace)
        os.environ["MRI_AGENT_FILE_ROOTS"] = str(workspace)
        os.environ["DMRI_DEFAULT_WORKSPACE"] = str(workspace)
        self.refresh_workspace_roots()
        self.refresh_workspace_tree()
        return workspace

    def _toggle_file_details(self, expanded):
        self.file_metadata.setVisible(expanded)
        self.file_details_button.setArrowType(qt.Qt.DownArrow if expanded else qt.Qt.RightArrow)

    def refresh_workspace_roots(self):
        current_path = self._selected_workspace_root()
        self.workspace_root_combo.blockSignals(True)
        self.workspace_root_combo.clear()
        roots = default_workspace_roots()
        if not roots:
            self.workspace_root_combo.addItem("No valid workspace roots found", "")
            self.workspace_root_combo.setEnabled(False)
            self.workspace_root_combo.blockSignals(False)
            return
        selected_index = 0
        for index, (label, path) in enumerate(roots):
            self.workspace_root_combo.addItem(f"{label} — {path}", path)
            if path == current_path:
                selected_index = index
        self.workspace_root_combo.setCurrentIndex(selected_index)
        self.workspace_root_combo.setEnabled(len(roots) > 1)
        self.workspace_root_combo.blockSignals(False)

    def refresh_workspace_tree(self):
        selected = self._selected_workspace_item()
        selected_path = selected["path"] if selected else ""
        self.workspace_tree.clear()
        root_path = self._selected_workspace_root()
        if not root_path:
            self.file_metadata.setHtml(
                "<p style='color:#667085;'>No workspace root.</p>"
            )
            self._set_workspace_buttons_enabled(False)
            self.workspace_summary_label.text = "No workspace root."
            return
        root_dir = Path(root_path)
        current_text = self.workspace_root_combo.currentText
        root_label = current_text.split(" — ", 1)[0] if current_text else root_dir.name
        root_metadata = self._workspace_metadata(str(root_dir), root_label, kind_override="folder")
        root_item = qt.QTreeWidgetItem(
            [
                root_dir.name or root_path,
                KIND_LABELS["folder"],
                root_metadata["subjectId"] or "—",
                root_metadata["space"] or "unknown",
                self._status_for_path(str(root_dir), "folder"),
            ]
        )
        self._set_tree_item_data(root_item, root_metadata, True)
        self.workspace_tree.addTopLevelItem(root_item)
        self._populate_tree(root_item, root_dir, root_label, 0)
        root_item.setExpanded(True)
        self._refresh_workspace_statuses()
        restored_selection = self._select_workspace_path(selected_path) if selected_path else False
        if not restored_selection:
            self.file_metadata.setHtml(
                "<p style='color:#667085;'>Select a file.</p>"
            )
            self._set_workspace_buttons_enabled(False)

    def _populate_tree(self, parent_item, directory: Path, root_label: str, depth: int):
        if depth >= MAX_TREE_DEPTH:
            parent_item.addChild(qt.QTreeWidgetItem(["… deeper levels hidden", "Truncated"]))
            return
        try:
            children = sorted(
                [child for child in directory.iterdir() if not child.name.startswith(".")],
                key=lambda entry: (entry.is_file(), entry.name.lower()),
            )
        except OSError as exc:
            parent_item.addChild(qt.QTreeWidgetItem([f"[unreadable] {exc}", "Error"]))
            return

        for index, child in enumerate(children):
            if index >= MAX_TREE_ITEMS_PER_DIR:
                parent_item.addChild(
                    qt.QTreeWidgetItem(
                        [f"… {len(children) - MAX_TREE_ITEMS_PER_DIR} more entries hidden", "Truncated", "—", "—", "—"]
                    )
                )
                break
            if child.is_dir():
                metadata = self._workspace_metadata(str(child), root_label, kind_override="folder")
                item = qt.QTreeWidgetItem(
                    [
                        child.name,
                        KIND_LABELS["folder"],
                        metadata["subjectId"] or "—",
                        metadata["space"] or "unknown",
                        self._status_for_path(str(child), "folder"),
                    ]
                )
                self._set_tree_item_data(item, metadata, True)
                parent_item.addChild(item)
                self._populate_tree(item, child, root_label, depth + 1)
            else:
                metadata = self._workspace_metadata(str(child), root_label)
                kind = metadata["kind"]
                item = qt.QTreeWidgetItem(
                    [
                        child.name,
                        KIND_LABELS.get(kind, kind),
                        metadata["subjectId"] or "—",
                        metadata["space"] or "unknown",
                        self._status_for_path(str(child), kind),
                    ]
                )
                self._set_tree_item_data(item, metadata, False)
                parent_item.addChild(item)

    def _set_tree_item_data(self, item, metadata: dict[str, Any], is_dir: bool):
        item.setData(0, qt.Qt.UserRole, metadata.get("path", ""))
        item.setData(0, qt.Qt.UserRole + 1, metadata.get("rootLabel", ""))
        item.setData(0, qt.Qt.UserRole + 2, int(is_dir))
        item.setData(0, qt.Qt.UserRole + 3, metadata.get("kind", ""))
        item.setData(0, qt.Qt.UserRole + 4, metadata.get("subjectId", ""))
        item.setData(0, qt.Qt.UserRole + 5, metadata.get("space", ""))

    def _selected_workspace_item(self):
        item = self.workspace_tree.currentItem()
        if item is None:
            return None
        path = item.data(0, qt.Qt.UserRole)
        root_label = item.data(0, qt.Qt.UserRole + 1) or ""
        is_dir = bool(item.data(0, qt.Qt.UserRole + 2))
        kind = item.data(0, qt.Qt.UserRole + 3) or ""
        subject_id = item.data(0, qt.Qt.UserRole + 4) or ""
        space = item.data(0, qt.Qt.UserRole + 5) or ""
        if not path:
            return None
        return {
            "path": str(path),
            "rootLabel": str(root_label),
            "isDir": is_dir,
            "kind": str(kind),
            "subjectId": str(subject_id),
            "space": str(space),
        }

    def _selected_workspace_root(self) -> str:
        index = self.workspace_root_combo.currentIndex
        if index < 0:
            return ""
        value = self.workspace_root_combo.itemData(index)
        return str(value or "")

    def on_workspace_selection_changed(self):
        self.file_details_button.setChecked(False)
        item = self._selected_workspace_item()
        if item is None:
            self._set_workspace_buttons_enabled(False)
            return
        if item["isDir"]:
            directory = Path(item["path"])
            summary = self._directory_summary_html(directory, item["rootLabel"])
            self.file_metadata.setHtml(summary)
            self._set_workspace_buttons_enabled(False)
            return
        metadata = collect_file_metadata(item["path"], item["rootLabel"])
        self.file_metadata.setHtml(self._metadata_to_html(metadata, title="Selected file"))
        self._set_workspace_buttons_enabled(True)
        self.load_file_button.setEnabled(item["kind"] in SUPPORTED_FILE_KINDS)

    def on_workspace_item_activated(self, _item=None, _column=0):
        selected = self._selected_workspace_item()
        if selected and not selected["isDir"] and selected["kind"] in SUPPORTED_FILE_KINDS:
            self.on_load_selected_file()

    def on_load_selected_file(self):
        selected = self._selected_workspace_item()
        if selected is None or selected["isDir"]:
            slicer.util.infoDisplay("Choose a file from the workspace tree first.")
            return
        try:
            asset = self._load_path_into_scene(selected["path"], selected["rootLabel"])
        except Exception as exc:  # noqa: BLE001
            slicer.util.errorDisplay(str(exc))
            return
        if asset is not None:
            self.add_entry(
                "SYSTEM",
                f"Loaded {Path(selected['path']).name} into the scene as {asset.kind}.",
            )
            self._refresh_workspace_statuses()
        else:
            self.add_entry("SYSTEM", f"Loaded scene file {Path(selected['path']).name}.")

    def sync_scene_assets(self):
        for class_name in SCENE_NODE_CLASSES:
            try:
                nodes = slicer.util.getNodesByClass(class_name)
            except Exception:  # noqa: BLE001
                continue
            for node in nodes:
                self.asset_registry.register_node(node)
        self._refresh_workspace_statuses()

    def on_insert_selected_file_into_prompt(self):
        selected = self._selected_workspace_item()
        if selected is None or selected["isDir"]:
            slicer.util.infoDisplay("Choose a file from the workspace tree first.")
            return
        cursor = self.prompt_edit.textCursor()
        current = self.prompt_edit.toPlainText()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        prefix = " " if start and not current[start - 1].isspace() else ""
        suffix = " " if end < len(current) and not current[end].isspace() else ""
        cursor.insertText(prefix + selected["path"] + suffix)
        self.prompt_edit.setTextCursor(cursor)
        self.show_chat_window(focus_prompt=True)

    def _load_path_into_scene(self, path: str, root_label: str):
        existing = self.asset_registry.get_by_path(path)
        if existing is not None:
            node = slicer.mrmlScene.GetNodeByID(existing.mrml_node_id)
            if node is not None:
                self._apply_default_visualization(node, existing.kind)
            return existing

        kind = detect_file_kind(path)
        if kind == "scene":
            if not slicer.util.loadScene(path):
                raise RuntimeError(f"Failed to load Slicer scene: {path}")
            self.sync_scene_assets()
            return None

        file_type = self._file_type_for_kind(kind)
        if file_type is None:
            raise RuntimeError(f"Unsupported file type for loading: {path}")
        properties = {"labelmap": True} if kind == "labelmap" else {}
        loaded = slicer.util.loadNodeFromFile(path, file_type, properties, returnNode=True)
        node = self._normalize_loaded_node(loaded)
        if node is None:
            raise RuntimeError(f"Slicer did not return a loaded node for: {path}")
        if kind == "labelmap" and not node.IsA("vtkMRMLLabelMapVolumeNode"):
            slicer.mrmlScene.RemoveNode(node)
            raise RuntimeError(f"Slicer did not load the mask as a labelmap: {path}")
        asset = self.asset_registry.register_node(
            node,
            workspace_path=path,
            source_root=root_label,
            kind=kind,
        )
        self._apply_default_visualization(node, asset.kind)
        self._refresh_workspace_statuses()
        return asset

    def _file_type_for_kind(self, kind: str) -> Optional[str]:
        mapping = {
            "scalar_volume": "VolumeFile",
            "diffusion_volume": "VolumeFile",
            "labelmap": "VolumeFile",
            "segmentation": "SegmentationFile",
            "fiber_bundle": "FiberBundleFile",
            "model": "ModelFile",
            "markups": "MarkupsFile",
        }
        return mapping.get(kind)

    def _normalize_loaded_node(self, loaded):
        if hasattr(loaded, "GetID"):
            return loaded
        if isinstance(loaded, tuple) and len(loaded) == 2:
            success, node = loaded
            if success and hasattr(node, "GetID"):
                return node
        return None

    def _apply_default_visualization(self, node, kind: str):
        app_logic = slicer.app.applicationLogic()
        selection_node = app_logic.GetSelectionNode()
        if kind in {"scalar_volume", "diffusion_volume"}:
            try:
                node.CreateDefaultDisplayNodes()
            except AttributeError:
                pass
            display_node = node.GetDisplayNode() if hasattr(node, "GetDisplayNode") else None
            if display_node is not None:
                if hasattr(display_node, "AutoWindowLevelOn"):
                    display_node.AutoWindowLevelOn()
                if hasattr(display_node, "SetVisibility"):
                    display_node.SetVisibility(True)
            selection_node.SetReferenceActiveVolumeID(node.GetID())
            selection_node.SetReferenceSecondaryVolumeID("")
            selection_node.SetReferenceActiveLabelVolumeID("")
            app_logic.PropagateVolumeSelection()
            slicer.util.setSliceViewerLayers(
                background=node,
                foreground=None,
                label=None,
                fit=True,
                rotateToVolumePlane=True,
            )
            qt.QTimer.singleShot(
                120,
                lambda node_id=node.GetID(): self._fit_active_volume_views(node_id),
            )
            return
        if kind == "labelmap":
            try:
                selection_node.SetReferenceActiveLabelVolumeID(node.GetID())
                app_logic.PropagateVolumeSelection()
            except AttributeError:
                pass
            slicer.util.resetSliceViews()
            return
        try:
            node.CreateDefaultDisplayNodes()
        except AttributeError:
            pass
        display_node = node.GetDisplayNode() if hasattr(node, "GetDisplayNode") else None
        if display_node is None:
            return
        try:
            display_node.SetVisibility(True)
        except AttributeError:
            pass
        if kind == "segmentation":
            for method_name in ("SetVisibility2D", "SetVisibility3D"):
                if hasattr(display_node, method_name):
                    getattr(display_node, method_name)(True)
        if kind in {"fiber_bundle", "model", "markups"} and hasattr(display_node, "SetVisibility3D"):
            display_node.SetVisibility3D(True)
        if kind in {"fiber_bundle", "model"}:
            try:
                slicer.util.resetThreeDViews()
            except Exception:
                pass

    def _set_workspace_buttons_enabled(self, enabled: bool):
        self.load_file_button.setEnabled(enabled)
        self.insert_file_context_button.setEnabled(enabled)

    def _metadata_to_html(self, metadata: dict[str, Any], title: str = "Metadata") -> str:
        rows = []
        for key in sorted(metadata.keys()):
            value = metadata[key]
            if value in ("", None):
                continue
            rows.append(
                f"<tr><td style='padding:2px 8px 2px 0;color:#94A3B8;vertical-align:top;'>{html.escape(str(key))}</td>"
                f"<td style='padding:2px 0;color:#CBD5E1;'>{html.escape(str(value))}</td></tr>"
            )
        if not rows:
            rows.append(
                "<tr><td colspan='2' style='color:#94A3B8;'>No structured metadata available.</td></tr>"
            )
        return (
            f"<div style=\"font-family:{UI_FONT_STACK};color:#CBD5E1;\">"
            f"<b style='color:#93C5FD;'>{html.escape(title)}</b><br><table style='margin-top:6px;'>"
            + "".join(rows)
            + "</table></div>"
        )

    def _markdown_to_html_fragment(self, text: str, color: str) -> str:
        clean = textwrap.dedent(text or "").strip("\n")
        if not clean:
            return ""
        body = render_markdown_fragment(clean)
        return (
            f"<div lang='zh-CN' style=\"font-family:{UI_FONT_STACK};color:{color};"
            "font-size:13px;font-weight:400;line-height:145%;\">"
            "<style>"
            "p { margin:0 0 9px 0; }"
            "li { margin:0 0 4px 0; }"
            "ul, ol { margin:0 0 9px 16px; padding-left:4px; }"
            "blockquote { margin:8px 0; padding:7px 10px; border-left:2px solid #60A5FA; color:#D1D5DB; }"
            "hr { color:#4B5563; background:#4B5563; height:1px; border:0; margin:10px 0; }"
            f"pre, code {{ font-family:{MONO_FONT_STACK}; }}"
            "pre { white-space:pre-wrap; background:#0F172A; color:#F3F4F6; padding:10px; border:1px solid #374151; }"
            "code { background:#0F172A; color:#BFDBFE; padding:1px 3px; }"
            "h1, h2, h3, h4, h5, h6 { color:#F1F5F9; margin:12px 0 6px 0; font-weight:600; }"
            "h1 { font-size:16px; } h2 { font-size:14px; } h3 { font-size:13px; }"
            "h4, h5, h6 { font-size:13px; }"
            "a { color:#93C5FD; } strong { color:#F1F5F9; font-weight:600; }"
            "</style>"
            f"{body}</div>"
        )

    def _directory_summary_html(self, directory: Path, root_label: str) -> str:
        try:
            children = [child for child in directory.iterdir() if not child.name.startswith(".")]
        except OSError as exc:
            return f"<p style='color:#B42318;'>Failed to read directory: {html.escape(str(exc))}</p>"
        subdirs = sum(1 for child in children if child.is_dir())
        supported_files = sum(
            1
            for child in children
            if child.is_file() and detect_file_kind(child) in SUPPORTED_FILE_KINDS
        )
        data = {
            "path": str(directory),
            "rootLabel": root_label,
            "subjectId": "",
            "space": "",
            "subdirectories": subdirs,
            "supportedFiles": supported_files,
        }
        return self._metadata_to_html(data, title="Selected directory")

    def _normalize_agent_output_path(self, raw_path: str) -> str:
        path = str(raw_path or "").strip()
        if not path:
            return path
        aliases: list[tuple[str, str]] = []
        aliases_env = os.environ.get("MRI_AGENT_PATH_ALIASES", "").strip()
        if aliases_env:
            for item in aliases_env.split(","):
                token = item.strip()
                if not token or "=" not in token:
                    continue
                legacy_prefix, canonical_prefix = token.split("=", 1)
                legacy_prefix = legacy_prefix.strip().rstrip("/\\")
                canonical_prefix = canonical_prefix.strip().rstrip("/\\")
                if legacy_prefix and canonical_prefix:
                    aliases.append((legacy_prefix, canonical_prefix))
        for legacy_prefix, canonical_prefix in aliases:
            if path == legacy_prefix or path.startswith(legacy_prefix + "/"):
                suffix = path[len(legacy_prefix):]
                normalized = canonical_prefix + suffix
                normalized_path = Path(normalized)
                # Prefer canonical processed root whenever available.
                if normalized_path.exists() or not Path(path).exists():
                    return normalized
        if "/data_processed/" in path:
            normalized = path.replace("/data_processed/", "/processed/")
            if Path(normalized).exists() or not Path(path).exists():
                return normalized
        if path.endswith("/data_processed"):
            normalized = path[: -len("/data_processed")] + "/processed"
            if Path(normalized).exists() or not Path(path).exists():
                return normalized
        return path

    def _prioritize_primary_tract_outputs(self, paths: list[str]) -> list[str]:
        if not paths:
            return paths
        seen: set[str] = set()
        selected: list[str] = []
        second_tensor_candidates: list[str] = []
        for path in paths:
            lower = path.lower()
            if "tractswithsecondtensor" in lower:
                second_tensor_candidates.append(path)
                continue
            if path not in seen:
                selected.append(path)
                seen.add(path)
        if selected:
            return selected
        # Fallback: keep second-tensor outputs only if no primary output exists.
        for path in second_tensor_candidates:
            if path not in seen:
                selected.append(path)
                seen.add(path)
        return selected

    def _register_output_paths(self, paths: list[str]):
        changed = False
        normalized_paths = [
            self._normalize_agent_output_path(str(raw_path or "").strip())
            for raw_path in paths
        ]
        for path in self._prioritize_primary_tract_outputs(normalized_paths):
            if not path:
                continue
            output_path = Path(path)
            metadata = collect_file_metadata(path, "Agent output") if output_path.exists() else {
                "path": path,
                "name": output_path.name or path,
                "kind": "folder" if str(path).endswith("/") else detect_file_kind(path),
                "subjectId": "",
                "space": infer_space(path),
                "suffix": "".join(output_path.suffixes) or output_path.suffix,
                "rootLabel": "Agent output",
                "missing": True,
            }
            self.recent_outputs[path] = metadata
            changed = True
        if changed:
            self.refresh_workspace_roots()
            self.refresh_workspace_tree()
            self.sync_scene_assets()

    def _dispatch_event(self, payload, generation=None):
        generation = self._session_generation if generation is None else generation
        self._pending_events.put((generation, "event", payload))

    def _dispatch_error(self, exc, generation=None):
        generation = self._session_generation if generation is None else generation
        self._pending_events.put((generation, "error", str(exc)))

    def _drain_pending_events(self):
        while True:
            try:
                record = self._pending_events.get_nowait()
            except queue.Empty:
                break
            if len(record) != 3:
                continue
            generation, kind, payload = record
            if generation != self._session_generation:
                continue
            self._last_event_at = time.time()
            if kind == "event":
                self._last_event_kind = payload.get("type") or payload.get("_sse_event") or "event"
                finish_reason = (payload.get("value") or {}).get("reason") if self._last_event_kind == "finished" else None
                if self._last_event_kind != "error" and finish_reason != "length":
                    self._last_error_text = ""
                self.handle_event(payload)
            else:
                self._last_error_text = str(payload)
                self._last_event_kind = "stream error"
                self._awaiting_response = False
                self.add_entry("ERROR", str(payload))

    def _clear_user_question(self):
        was_visible = self.question_card.request is not None
        self.question_card.clear()
        if was_visible:
            self.prompt_card.show()
            self.transcript.setMinimumHeight(160)
            self._apply_chat_height()

    def _show_user_question(self, request):
        if request.get("request_id") in self._resolved_question_ids:
            return
        newly_shown = not self.question_card.request or self.question_card.request["request_id"] != request.get("request_id")
        self.question_card.show_request(request)
        if newly_shown:
            self.prompt_card.hide()
            self.transcript.setMinimumHeight(100)
            self._apply_chat_height()
            qt.QTimer.singleShot(0, lambda: self._scroll_to_widget(self.question_card.widget))
        self._awaiting_response = True
        self.current_stream_index = None
        self._render_chat_activity()

    def on_user_input_submit(self, response):
        generation = self._session_generation
        def send():
            try:
                self.logic.respond_to_user_input(response)
            except Exception as exc:
                self._dispatch_event({"type": "user_input_invalid", "value": {
                    "request_id": response["request_id"], "message": str(exc),
                }}, generation)
        threading.Thread(target=send, daemon=True, name="dmri-user-answer").start()

    def handle_event(self, payload):
        kind = payload.get("type")
        if payload.get("_sse_event") == "ready":
            self._set_session_status("Streaming", "#ECFDF3", "#065F46", "#86EFAC")
            self._set_stream_status("Ready", "#ECFDF3", "#065F46", "#86EFAC")
            return
        if kind == "user_input_requested":
            self._show_user_question(payload["value"])
            return
        if kind == "user_input_resolved":
            value = payload["value"]
            request = value["request"]
            request_id = request["request_id"]
            if request_id not in self._resolved_question_ids:
                self._resolved_question_ids.add(request_id)
                self.add_entry("USER", answer_summary(request, value.get("response")))
            if self.question_card.request and self.question_card.request["request_id"] == request_id:
                self._clear_user_question()
            self._render_chat_activity()
            return
        if kind == "user_input_invalid":
            value = payload["value"]
            if self.question_card.request and self.question_card.request["request_id"] == value.get("request_id"):
                self.question_card.show_error(str(value.get("message") or "Please review your answer."))
            return
        if kind == "content":
            text = payload.get("value")
            if isinstance(text, str) and text:
                self.append_stream("AGENT", text)
            return
        if kind == "thought":
            value = payload.get("value") or {}
            if isinstance(value, dict):
                description = str(value.get("description") or "")
                if description:
                    index = self._reasoning_activity_index
                    if index is None or index >= len(self.transcript_entries):
                        self._reasoning_activity_index = self.add_entry("THINKING", description)
                    else:
                        self.transcript_entries[index]["text"] = description
                        self._transcript_render_timer.stop()
                        self.render_transcript()
            return
        if kind == "finished":
            self._clear_user_question()
            reply_index = self.current_stream_index
            scrollbar = self.transcript.verticalScrollBar()
            follow_reply = scrollbar.maximum - scrollbar.value <= 32 or self._transcript_scroll_pending
            self.current_stream_index = None
            self._reasoning_activity_index = None
            self._awaiting_response = False
            self._cancel_pending = False
            if self.pending_approval is not None:
                self.pending_approval = None
                self._set_approval_ui("No pending approval.", enabled=False)
            finish_reason = (payload.get("value") or {}).get("reason")
            if finish_reason == "cancelled":
                self.add_entry("STATUS", "Task stopped by user.")
            elif finish_reason == "length":
                self._last_error_text = "Model output was truncated; task incomplete."
                self.add_entry("STATUS", "Model output limit reached. Task incomplete; you can ask the agent to continue.")
            self._render_runtime_status()
            self._transcript_render_timer.stop()
            self.render_transcript()
            if follow_reply and reply_index is not None and finish_reason not in {"cancelled", "length"}:
                qt.QTimer.singleShot(0, lambda: self.transcript.scrollToAnchor(f"message-{reply_index}"))
            return
        if kind == "info":
            self.add_entry("INFO", str(payload.get("value", "")))
            return
        if kind == "error":
            self._clear_user_question()
            value = payload.get("value", {})
            if isinstance(value, dict):
                message = value.get("error", {}).get("message", value)
            else:
                message = value
            self._awaiting_response = False
            self._cancel_pending = False
            self._last_error_text = str(message)
            self.add_entry("ERROR", str(message))
            return
        if kind == "usage":
            return
        if kind == "plan_ready":
            value = payload.get("value", {})
            label = value.get("current") or "Plan"
            preview, details = plan_review(value)
            self.pending_approval = {
                "type": "plan",
                "id": value.get("planId", ""),
                "label": label,
            }
            self._awaiting_response = False
            self._set_approval_ui(
                "Review plan before execution",
                enabled=True,
                summary=preview,
                details=details,
            )
            self.add_entry("PLAN", details, summary=f"Plan · {preview}")
            if self.auto_approve_box.checked:
                self.on_approval(True)
            return
        if kind in {"tool_call_request", "tool_call"}:
            value = payload.get("value", {})
            call_id = value.get("callId") or value.get("call_id") or ""
            name = value.get("name", "tool")
            args = value.get("args") or {}
            action = tool_activity(name, args)
            is_stage = name in {"execute_stage", "execute_slicer_stage"}
            preview, details = tool_review(name, args)
            self.pending_approval = {"type": "tool", "id": call_id, "label": action}
            self._awaiting_response = False
            self._set_approval_ui(
                "Allow this processing stage?" if is_stage else "Allow this operation?",
                enabled=True,
                summary=preview,
                details=details,
            )
            if is_stage and details:
                self.add_entry("PLAN", details, summary=f"Plan · {preview}")
            self._upsert_tool_activity(call_id, f"Tool: {name}\n\n{details}", f"Awaiting approval · {action}")
            if self.auto_approve_box.checked:
                self.on_approval(True)
            return
        if kind == "tool_call_start":
            value = payload.get("value", {})
            call_id = value.get("callId") or value.get("call_id") or ""
            name = value.get("name", "tool")
            args = value.get("args") or {}
            action = tool_activity(name, args)
            self._tool_activity_labels[call_id] = action
            details = f"Tool: {name}\n\nArguments:\n{self._compact_json(args)}"
            self._upsert_tool_activity(call_id, details, f"Running · {action}")
            return
        if kind in {"tool_call_response", "tool_response"}:
            value = payload.get("value", {})
            output = value.get("output", "")
            name = value.get("name", "tool")
            call_id = value.get("callId") or value.get("call_id") or ""
            action = self._tool_activity_labels.pop(call_id, tool_activity(name, {}))
            output_paths = [str(path) for path in value.get("output_paths") or []]
            extra = ""
            if output_paths:
                extra = "\n\nOutputs:\n" + "\n".join(output_paths)
                self._register_output_paths(output_paths)
            body = output.strip() if isinstance(output, str) else self._compact_json(output)
            if len(body) > 6000:
                body = body[:6000] + "\n[Output preview truncated in UI]"
            outcome = tool_outcome(output)
            self._upsert_tool_activity(
                call_id, f"Tool: {name}\n\n{body or 'completed'}{extra}",
                f"{outcome} · {action}",
            )
            if name == "view_image" and isinstance(output, str):
                try:
                    observation = json.loads(output)
                    if observation.get("kind") == "image_observation" and isinstance(observation.get("image"), dict):
                        self.transcript_entries.append({"role": "IMAGE", "image": observation["image"]})
                        self.render_transcript()
                except (ValueError, AttributeError):
                    pass
            return
        if kind in {"stage_start", "stage_done"}:
            value = payload.get("value", {})
            stage = str(value.get("stage") or "processing stage")
            if kind == "stage_start":
                self.add_entry("STATUS", f"Started · {stage}")
            else:
                status = str(value.get("status") or "incomplete").lower()
                elapsed = value.get("elapsed")
                timing = f" · {round(float(elapsed))}s" if isinstance(elapsed, (int, float)) else ""
                prefix = {"done": "Completed", "failed": "Failed", "error": "Failed", "cancelled": "Cancelled"}.get(status, "Incomplete")
                self.add_entry("STATUS", f"{prefix} · {stage}{timing}")
            return
        if kind == "shutdown_complete":
            self._awaiting_response = False
            self._set_session_status("Stopped", "#F2F4F7", "#344054", "#D0D5DD")
            self._set_stream_status("Idle", "#FEF3C7", "#92400E", "#FCD34D")

    def add_entry(self, role: str, text: str, summary: str = ""):
        if not text:
            return
        if role in {"INFO", "SYSTEM", "USAGE"}:
            return
        self.transcript_entries.append({"role": role, "text": text, "summary": summary})
        self._transcript_render_timer.stop()
        self.render_transcript()
        return len(self.transcript_entries) - 1

    def _upsert_tool_activity(self, call_id: str, text: str, summary: str):
        index = self._tool_activity_by_call.get(call_id)
        if index is None or index >= len(self.transcript_entries):
            index = self.add_entry("TOOL", text, summary=summary)
            if call_id and index is not None:
                self._tool_activity_by_call[call_id] = index
            return
        self.transcript_entries[index].update(text=text, summary=summary)
        self._transcript_render_timer.stop()
        self.render_transcript()

    def append_stream(self, role: str, text: str):
        if self.current_stream_index is None or self.current_stream_index != len(self.transcript_entries) - 1:
            self.transcript_entries.append({"role": role, "text": text})
            self.current_stream_index = len(self.transcript_entries) - 1
        else:
            self.transcript_entries[self.current_stream_index]["text"] += text
        if not self._transcript_render_timer.isActive():
            self._transcript_render_timer.start()

    def _on_transcript_link_clicked(self, url):
        address = url.toString()
        prefix, separator, raw_index = address.partition(":")
        if prefix not in {"entry", "activity", "reply", "image"} or not separator:
            return
        try:
            index = int(raw_index)
        except ValueError:
            return
        if not 0 <= index < len(self.transcript_entries):
            return
        if prefix == "image":
            from DMRIAgentLib.chat_render import image_preview_path
            path = image_preview_path(self.transcript_entries[index].get("image") or {})
            if path is not None:
                qt.QDesktopServices.openUrl(qt.QUrl.fromLocalFile(str(path)))
            return
        if prefix == "reply":
            self.transcript.scrollToAnchor(f"message-{index}")
            return
        key = index if prefix == "entry" else f"activity:{index}"
        if key in self._expanded_entries:
            self._expanded_entries.remove(key)
        else:
            self._expanded_entries.add(key)
        self.render_transcript()

    def render_transcript(self):
        if self.pending_approval is not None:
            self._update_approval_layout()
        scroll_bar = self.transcript.verticalScrollBar()
        old_value = scroll_bar.value
        old_maximum = scroll_bar.maximum
        if callable(old_value):
            old_value = old_value()
        if callable(old_maximum):
            old_maximum = old_maximum()
        was_at_bottom = self._transcript_scroll_pending or old_maximum - old_value <= 32
        if self._transcript_paint_pending and self._transcript_scroll_target is not None:
            was_at_bottom, old_value = self._transcript_scroll_target
        body = render_conversation(
            self.transcript_entries, self._expanded_entries, self._markdown_to_html_fragment,
            working=bool(self._awaiting_response or self.pending_approval),
            image_width=max(80, int(self.transcript.viewport().width) - 16),
        )
        rendered_html = (
            f"<div lang='zh-CN' style=\"font-family:{UI_FONT_STACK};font-weight:400;background:#111827;\">"
            + body + "</div>"
        )
        if rendered_html == self._last_transcript_html:
            return
        # setHtml resets the viewport to the start of the conversation. Keep
        # that intermediate document hidden until layout and scrolling settle.
        if not self._transcript_paint_pending:
            self._transcript_updates_enabled = self.transcript.viewport().updatesEnabled
            self._transcript_paint_pending = True
            self.transcript.viewport().setUpdatesEnabled(False)
        self._transcript_scroll_target = (was_at_bottom, old_value)
        self._transcript_follow_tail = was_at_bottom
        self._transcript_layout_size = None
        try:
            self.transcript.setHtml(rendered_html)
        except Exception:
            self._finish_transcript_paint()
            raise
        self._last_transcript_html = rendered_html
        self._transcript_render_revision += 1
        revision = self._transcript_render_revision
        if was_at_bottom:
            self._transcript_scroll_pending = True
        maximum = scroll_bar.maximum
        if callable(maximum):
            maximum = maximum()
        scroll_bar.setValue(maximum if was_at_bottom else min(old_value, maximum))
        # QTextBrowser updates its scroll range after setHtml returns. Scroll on
        # the next UI event so streamed content stays visible above the activity bar.
        qt.QTimer.singleShot(0, lambda: self._settle_transcript_scroll(revision, was_at_bottom, old_value))

    def _settle_transcript_scroll(self, revision: int, follow_tail: bool, old_value: int):
        if revision != self._transcript_render_revision:
            return
        viewport = self.transcript.viewport()
        size = (int(viewport.width), int(viewport.height))
        if size != self._transcript_layout_size:
            self._transcript_layout_size = size
            # Parent layouts can resize the viewport after the first callback.
            # Reveal only once its geometry survives a complete UI event turn.
            qt.QTimer.singleShot(0, lambda: self._settle_transcript_scroll(revision, follow_tail, old_value))
            return
        try:
            document = self.transcript.document
            document.documentLayout().blockBoundingRect(document.lastBlock())
            scroll_bar = self.transcript.verticalScrollBar()
            maximum = scroll_bar.maximum
            if callable(maximum):
                maximum = maximum()
            scroll_bar.setValue(maximum if follow_tail else min(old_value, maximum))
            self._transcript_scroll_pending = False
        finally:
            self._finish_transcript_paint()

    def _on_transcript_scroll_range_changed(self, minimum: int, maximum: int):
        scroll_bar = self.transcript.verticalScrollBar()
        if self._transcript_paint_pending and self._transcript_scroll_target is not None:
            follow_tail, old_value = self._transcript_scroll_target
            scroll_bar.setValue(maximum if follow_tail else min(old_value, maximum))
        elif self._transcript_follow_tail:
            scroll_bar.setValue(maximum)

    def _on_transcript_scroll_value_changed(self, value: int):
        if not self._transcript_paint_pending:
            self._transcript_follow_tail = self.transcript.verticalScrollBar().maximum - value <= 32

    def _finish_transcript_paint(self):
        if self._transcript_paint_pending:
            self._transcript_paint_pending = False
            self._transcript_scroll_target = None
            self._transcript_layout_size = None
            self.transcript.viewport().setUpdatesEnabled(self._transcript_updates_enabled)

    def _compact_json(self, value: Any) -> str:
        if value in (None, "", {}, []):
            return ""
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False, indent=2)

    def _summarize_event(self, kind: str, value: Any) -> str:
        if isinstance(value, str):
            return f"{kind} · {value}"
        if not isinstance(value, dict):
            return f"{kind} · {self._compact_json(value)}"
        parts = []
        for key in ("status", "stage", "name", "message", "detail", "path"):
            raw = value.get(key)
            if raw:
                parts.append(str(raw))
        if not parts:
            return f"{kind} · {self._compact_json(value)}"
        return " · ".join([kind, *parts])

    def _workspace_metadata(
        self,
        path: str,
        root_label: str,
        kind_override: Optional[str] = None,
    ) -> dict[str, Any]:
        metadata = collect_file_metadata(path, root_label)
        if kind_override is not None:
            metadata["kind"] = kind_override
        return metadata

    def _workspace_filter_query(self) -> str:
        return self.workspace_search_edit.text.strip().lower()

    def _item_matches_workspace_filters(self, item) -> bool:
        query = self._workspace_filter_query()
        if not query:
            return True
        values = [
            item.text(0),
            str(item.data(0, qt.Qt.UserRole) or ""),
            str(item.data(0, qt.Qt.UserRole + 4) or ""),
            str(item.data(0, qt.Qt.UserRole + 5) or ""),
            str(item.data(0, qt.Qt.UserRole + 3) or ""),
        ]
        return any(query in value.lower() for value in values if value)

    def _apply_workspace_filters(self, *_args):
        if self.workspace_tree.topLevelItemCount == 0:
            self.workspace_summary_label.text = "No workspace data is loaded."
            return

        root_item = self.workspace_tree.topLevelItem(0)
        stats = {"visibleDirs": 0, "visibleFiles": 0}

        def walk(item):
            is_dir = bool(item.data(0, qt.Qt.UserRole + 2))
            matches_self = self._item_matches_workspace_filters(item)
            child_visible = False
            for index in range(item.childCount()):
                if walk(item.child(index)):
                    child_visible = True
            visible = matches_self or child_visible or item is root_item
            item.setHidden(not visible)
            if visible:
                if is_dir:
                    stats["visibleDirs"] += 1
                else:
                    stats["visibleFiles"] += 1
            return visible

        walk(root_item)
        self.workspace_tree.expandToDepth(1 if self._workspace_filter_query() else 0)
        self.workspace_summary_label.text = (
            f"{stats['visibleFiles']} files · {stats['visibleDirs']} folders"
        )

    def _refresh_workspace_statuses(self):
        def walk(item):
            path = str(item.data(0, qt.Qt.UserRole) or "")
            kind = str(item.data(0, qt.Qt.UserRole + 3) or "")
            if path:
                item.setText(4, self._status_for_path(path, kind))
            for index in range(item.childCount()):
                walk(item.child(index))

        for index in range(self.workspace_tree.topLevelItemCount):
            walk(self.workspace_tree.topLevelItem(index))
        self._apply_workspace_filters()


    def _status_for_path(self, path: str, kind: str) -> str:
        flags: list[str] = []
        if self.asset_registry.get_by_path(path) is not None:
            flags.append("Loaded")
        if path in self.recent_outputs:
            flags.append("Output")
        if not flags and kind == "folder":
            return "—"
        return " · ".join(flags) if flags else "Available"

    def _find_workspace_item_by_path(self, target_path: str):
        def walk(item):
            if str(item.data(0, qt.Qt.UserRole) or "") == target_path:
                return item
            for index in range(item.childCount()):
                match = walk(item.child(index))
                if match is not None:
                    return match
            return None

        for index in range(self.workspace_tree.topLevelItemCount):
            match = walk(self.workspace_tree.topLevelItem(index))
            if match is not None:
                return match
        return None

    def _select_workspace_path(self, target_path: str) -> bool:
        item = self._find_workspace_item_by_path(target_path)
        if item is None:
            return False
        parent = item.parent()
        while parent is not None:
            parent.setExpanded(True)
            parent = parent.parent()
        self.workspace_tree.setCurrentItem(item)
        self.workspace_tree.scrollToItem(item)
        return True

    def _toggle_approval_details(self, expanded: bool):
        self.approval_details_edit.setVisible(expanded)
        self.approval_details_button.text = "Hide technical details" if expanded else "View technical details"
        self._update_approval_layout()
        if self.approval_card.isVisible():
            qt.QTimer.singleShot(0, lambda: self._scroll_to_widget(self.approval_card))

    def _update_approval_layout(self):
        # Slicer's module scroll area can retain the collapsed minimum height.
        # Propagate the expanded card's real minimum before the next paint.
        self.approval_card.setMinimumHeight(0)
        self.approval_card.layout().invalidate()
        self.approval_card.layout().activate()
        hint = self.approval_card.minimumSizeHint
        hint = hint() if callable(hint) else hint
        height = hint.height
        height = height() if callable(height) else height
        # Wrapped explanatory labels need more height in a narrow side panel.
        # minimumSizeHint alone omits this and can overlap the details button.
        layout = self.approval_card.layout()
        if layout.hasHeightForWidth():
            height = max(height, layout.totalHeightForWidth(int(self.approval_card.width)))
        self.approval_card.setMinimumHeight(max(0, int(height)))
        self.approval_card.updateGeometry()
        self._apply_chat_height()

    def _set_approval_ui(self, label: str, enabled: bool, summary: str = "", details: str = ""):
        self.approval_label.text = label
        self.approval_summary_label.setHtml(review_html(summary))
        self.approval_summary_label.setVisible(enabled and bool(summary))
        self.approval_details_edit.setPlainText(details)
        self.approval_details_button.setChecked(False)
        self.approval_details_button.text = "View technical details"
        self.approval_details_button.setVisible(enabled and bool(details))
        self.approval_details_edit.setVisible(False)
        self.approve_button.setEnabled(enabled)
        self.reject_button.setEnabled(enabled)
        self.approval_card.setVisible(enabled)
        self._update_approval_layout()
        self._render_chat_activity()
        if enabled:
            qt.QTimer.singleShot(0, lambda: self._scroll_to_widget(self.approval_card))


class DMRIAgentSlicerLogic(ServiceSlicerLogic, ScriptedLoadableModuleLogic):
    pass


class DMRIAgentSlicerWidget(ServiceWidgetMixin, BaseAgentPanelWidget):
    pass
