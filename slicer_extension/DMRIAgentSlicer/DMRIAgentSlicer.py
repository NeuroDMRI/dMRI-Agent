import json
import os
import queue
import time
import textwrap
import threading
from functools import partial
from pathlib import Path
from typing import Any, Optional

import qt
import slicer
from slicer.ScriptedLoadableModule import (
    ScriptedLoadableModule,
    ScriptedLoadableModuleLogic,
    ScriptedLoadableModuleWidget,
)

from DMRIAgentLib.service_client import ServiceError
from DMRIAgentLib.case_panel import CasesPanel
from DMRIAgentLib.service_integration import ServiceWidgetMixin, ServiceSlicerLogic
from DMRIAgentLib.runtime_bootstrap import peek_runtime_manager
from DMRIAgentLib.activity_summary import plan_review, tool_activity, tool_outcome, tool_review, review_html
from DMRIAgentLib.markdown_render import render_markdown_fragment
from DMRIAgentLib.chat_render import render_conversation
from DMRIAgentLib.question_card import QuestionCard, answer_summary


UI_FONT_FAMILY = "Noto Sans CJK SC"
UI_FONT_STACK = (
    "'Helvetica Neue','Segoe UI','Noto Sans CJK SC','Noto Sans CJK JP','WenQuanYi Micro Hei',"
    "'Microsoft YaHei','DejaVu Sans',sans-serif"
)
MONO_FONT_STACK = (
    "'Noto Sans Mono CJK SC','Noto Sans Mono CJK JP',"
    "'DejaVu Sans Mono',monospace"
)


CHAT_MINIMUM_HEIGHT = 300
CHAT_DEFAULT_HEIGHT = 600
APPROVAL_MODE_LABELS = (
    ("auto", "Auto review", "自动审批"),
    ("manual", "Manual approval", "逐次审批"),
    ("never", "No approval", "无需审批"),
)
MODULE_HELP_TEXT = (
    "Ask SlicerAgent to inspect Slicer views, run processing tools or edit a reversible segmentation draft. "
    "Visual sharing is requested when needed. Research use only."
)
MODULE_ACKNOWLEDGEMENT_TEXT = (
    "Developed by Fan’s Lab. "
    "Main contributors include Wei Zhang, Chengjin Li, and Guanlin Huang."
)

class DMRIAgentSlicer(ScriptedLoadableModule):
    def __init__(self, parent):
        super().__init__(parent)
        self.parent.title = "SlicerAgent"
        self.parent.categories = [""]  # Top level of Slicer’s Modules menu.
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


class PathDropFilter(qt.QObject):
    """Handle local file URLs before the text editors or Slicer's data importer."""

    def __init__(self, editor, targets):
        super().__init__()
        self.editor = editor
        self.targets = [(w, w.acceptDrops) for w in targets]
        for widget, _ in self.targets:
            widget.setAcceptDrops(True)
            widget.installEventFilter(self)

    def detach(self):
        for widget, previous in self.targets:
            try:
                widget.removeEventFilter(self)
                widget.setAcceptDrops(previous)
            except RuntimeError:
                pass
        self.targets = []

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in (qt.QEvent.DragEnter, qt.QEvent.DragMove, qt.QEvent.Drop):
            return False
        mime = event.mimeData()
        if not mime or not mime.hasUrls():
            return False
        paths = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = url.toLocalFile()
            if path and os.path.isabs(path):
                paths.append(qt.QDir.toNativeSeparators(path))
        if not paths or not (event.possibleActions() & qt.Qt.CopyAction):
            event.ignore()
            return True
        event.setDropAction(qt.Qt.CopyAction)
        event.accept()
        if kind == qt.QEvent.Drop:
            self.insert_paths(paths)
        return True

    def insert_paths(self, paths):
        # QTextCursor offsets use UTF-16. Preserve existing text, including a
        # selection, and keep one drop as one undoable edit in the composer.
        edit = self.editor
        cursor = edit.textCursor()
        cursor.setPosition(cursor.selectionEnd())
        text = edit.toPlainText().encode("utf-16-le")
        offset = 2 * cursor.position()
        before = text[:offset].decode("utf-16-le")
        after = text[offset:].decode("utf-16-le")

        def quote(path):
            if any(c in path for c in '"\r\n\t'):
                return json.dumps(path, ensure_ascii=False)
            return f'"{path}"' if any(c.isspace() for c in path) else path

        sep = "\n" if len(paths) > 1 else " "
        prefix = sep if before and not before[-1].isspace() else ""
        suffix = sep if after and not after[0].isspace() else ""
        cursor.insertText(prefix + sep.join(quote(path) for path in paths) + suffix)
        edit.setTextCursor(cursor)
        edit.setFocus()
        edit.ensureCursorVisible()


class BaseAgentPanelWidget(ScriptedLoadableModuleWidget):
    def setup(self):
        super().setup()
        self.logic = DMRIAgentSlicerLogic()
        self._pending_events = queue.Queue()
        self._session_generation = 0
        self._event_timer = qt.QTimer()
        self._event_timer.setInterval(100)
        self._event_timer.connect("timeout()", self._drain_pending_events)
        self._event_timer.start()
        self.pending_approval: Optional[dict[str, str]] = None
        self._approval_mode = "auto"
        self._approval_mode_error = ""
        self._resolved_question_ids: set[str] = set()
        self.transcript_entries: list[dict[str, Any]] = []
        self._tool_activity_by_call: dict[str, int] = {}
        self._tool_reviews: dict[str, dict[str, str]] = {}
        self._latest_tool_review: Optional[dict[str, str]] = None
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
        self._chat_fit_timer.connect("timeout()", self._fit_chat_height)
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
        self._apply_styles()

        self.chat_launcher_card = self._build_chat_launcher_card()
        self.connection_card = self._build_connection_card()
        self.session_controls = self._build_session_controls()
        self.chat_card = self._build_chat_card()
        self.cases_panel = CasesPanel(self)
        self._translate_controls()
        self._chat_wheel_filter = ChatWheelFilter(
            self.transcript, self._transcript_render_timer.start, self._chat_fit_timer.start,
        )
        for widget in (self.transcript, self.transcript.viewport()):
            widget.installEventFilter(self._chat_wheel_filter)
        self._path_drop_filter = PathDropFilter(self.prompt_edit, (
            self.parent, self.chat_card, self.transcript, self.transcript.viewport(),
            self.prompt_edit, self.prompt_edit.viewport(),
        ))
        slicer.app.connect("aboutToQuit()", self._remove_chat_event_filters)

        self.layout.addWidget(self.session_controls, 0)
        self.layout.addWidget(self.chat_card, 0)
        self.layout.addWidget(self.cases_panel.widget, 0)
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
        self.approval_mode_combo.connect("currentIndexChanged(int)", self._sync_approval_mode_from_toolbar)

        self._set_connection_state(False)
        self._set_session_status("No active session", "#F2F4F7", "#344054", "#D0D5DD")
        self._set_stream_status("Idle", "#FEF3C7", "#92400E", "#FCD34D")
        self._render_runtime_status()
        self._set_approval_ui("No pending approval.", enabled=False)
        self.render_transcript()
        qt.QTimer.singleShot(150, self._refresh_runtime_status)
        qt.QTimer.singleShot(0, self._fit_chat_height)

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
        # Data Probe is shared by all modules. Record explicit visibility even
        # when the entire dock is temporarily hidden or floating.
        probes = slicer.util.findChildren(dock, name="DataProbeCollapsibleWidget")
        probe = probes[0] if probes else None
        self._module_panel_state = (
            dock, panel, title, panel.helpAndAcknowledgmentVisible, compact_title,
            probe, probe is not None and not probe.isHidden(),
        )
        if probe is not None:
            probe.hide()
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
        dock, panel, title, help_visible, compact_title, probe, show_probe = state
        try:
            dock.setTitleBarWidget(title)
            panel.helpAndAcknowledgmentVisible = help_visible
            compact_title.deleteLater()
            if probe is not None:
                probe.setVisible(show_probe)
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
        drop_filter = getattr(self, "_path_drop_filter", None)
        if drop_filter is not None:
            drop_filter.detach()
            self._path_drop_filter = None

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
            QLineEdit, QPlainTextEdit, QTextBrowser {
              border:1px solid #CBD5E1; border-radius:6px;
              background:#FFFFFF; color:#1E293B; padding:6px;
            }
            QLabel#HeroTitle { font-size:20px; font-weight:600; }
            QLabel#HeroSubtitle, QLabel#MutedLabel { color:#94A3B8; font-size:12px; }
            QLabel#StatusBadge { border-radius:4px; padding:4px 6px; }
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
            QTextBrowser#ChatTranscriptView QScrollBar::handle:vertical:disabled { background:transparent; }
            QTextBrowser#ChatTranscriptView QScrollBar::add-line:vertical,
            QTextBrowser#ChatTranscriptView QScrollBar::sub-line:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar::add-line:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar::sub-line:vertical { height:0; }
            QTextBrowser#ChatTranscriptView QScrollBar::add-page:vertical,
            QTextBrowser#ChatTranscriptView QScrollBar::sub-page:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar::add-page:vertical,
            QPlainTextEdit#ChatPromptEdit QScrollBar::sub-page:vertical { background:transparent; }
            QComboBox#ModelProfileCombo::drop-down:disabled { border:none; width:0px; }
            QComboBox#ModelProfileCombo::down-arrow:disabled { image:none; width:0px; height:0px; }
        """)

    def _build_session_controls(self):
        frame = qt.QFrame()
        frame.setObjectName("SessionControlsFrame")
        frame.setStyleSheet("""
            QFrame#SessionControlsFrame { background:#161E2B; border:none; border-radius:8px; }
            QFrame#SessionControlsFrame QLabel, QFrame#SessionControlsFrame QCheckBox { color:#CBD5E1; }
            QFrame#SessionControlsFrame QCheckBox::indicator { width:13px; height:13px;
              border:1px solid #64748B; border-radius:3px; background:#0F172A; }
            QFrame#SessionControlsFrame QCheckBox::indicator:checked { background:#0284C7; border-color:#38BDF8; }
            QComboBox#ModelProfileCombo, QComboBox#ApprovalModeCombo { background:#0F172A; color:#E2E8F0; border:1px solid #475569;
              border-radius:5px; padding:4px 6px; }
        """)
        layout = qt.QVBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)
        self.model_controls_layout = qt.QHBoxLayout()
        self.model_controls_layout.setSpacing(4)
        self.llm_mode_combo = qt.QComboBox()
        self.llm_mode_combo.setObjectName("ModelProfileCombo")
        self.llm_mode_combo.setAccessibleName("Model")
        self.llm_mode_combo.setToolTip(
            "Switch models while idle to start a new chat. Model selection is locked while a task is running."
        )
        self.llm_mode_combo.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Fixed)
        self.llm_mode_combo.setSizeAdjustPolicy(qt.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.llm_mode_combo.setMinimumContentsLength(4)
        self.model_controls_layout.addWidget(self.llm_mode_combo, 1)
        layout.addLayout(self.model_controls_layout)
        saved = str(slicer.app.userSettings().value("DMRIAgent/WorkMode", "single") or "single")
        self._work_mode = saved if saved in {"single", "multi"} else "single"
        settings = slicer.app.userSettings()
        self._vision_enabled = str(settings.value("DMRIAgent/VisionEnabled", True)).lower() not in {"0", "false", "off"}
        prefs = os.environ.get("SLICER_AGENT_PREFS")
        self._language_settings = qt.QSettings(prefs, qt.QSettings.IniFormat) if prefs else settings
        language = str(self._language_settings.value("SlicerAgent/ResponseLanguage", "auto"))
        self._response_language = language if language in ("zh-CN", "en") else "auto"
        try:
            self._context_budget_tokens = int(settings.value("DMRIAgent/ContextBudgetTokens", 0))
        except (TypeError, ValueError):
            self._context_budget_tokens = 0
        if self._context_budget_tokens != 0 and not 32768 <= self._context_budget_tokens <= 2097152:
            self._context_budget_tokens = 0
        self.model_controls_layout.addWidget(self.approval_mode_combo)
        self.undo_draft_button = qt.QToolButton()
        self.undo_draft_button.setObjectName("UndoDraftButton")
        self.undo_draft_button.setFixedSize(28, 28)
        self.undo_draft_button.setIconSize(qt.QSize(20, 20))
        self.undo_draft_button.setIcon(self._create_undo_icon())
        self.undo_draft_button.setCursor(qt.Qt.PointingHandCursor)
        self.undo_draft_button.setStyleSheet(
            "QToolButton { background:transparent; border:none; border-radius:5px; }"
            "QToolButton:enabled:hover { background:#24334A; }"
        )
        self.undo_draft_button.connect("clicked(bool)", self._undo_draft)
        self.model_controls_layout.addWidget(self.undo_draft_button)
        return frame

    def _language_changed(self, index):
        if index < 0 or self._awaiting_response or self.pending_approval or self._cancel_pending:
            return
        self._response_language = str(self.settings_language_combo.itemData(index))
        self._language_settings.setValue("SlicerAgent/ResponseLanguage", self._response_language)
        self._language_settings.sync()
        self._translate_controls()
        self._translate_settings()
        if not self.transcript_entries:
            self.render_transcript()

    def _translate_controls(self):
        zh = self._response_language == "zh-CN"
        self.cases_panel.translate(zh)
        self.undo_draft_button.setAccessibleName("撤销草稿" if zh else "Undo draft")
        self.undo_draft_button.setToolTip(
            "本地撤销上一次分割草稿编辑，无需调用模型。" if zh else
            "Undo the latest SlicerAgent mask edit locally, without a model request."
        )
        blocked = self.approval_mode_combo.blockSignals(True)
        for mode, english, chinese in APPROVAL_MODE_LABELS:
            self.approval_mode_combo.setItemText(self.approval_mode_combo.findData(mode), chinese if zh else english)
        self.approval_mode_combo.blockSignals(blocked)
        metrics = self.approval_mode_combo.fontMetrics()
        text_width = max(metrics.horizontalAdvance(cn if zh else en) for _, en, cn in APPROVAL_MODE_LABELS)
        self.approval_mode_combo.setFixedWidth(text_width + 34)
        self.approval_mode_combo.setToolTip(
            "自动审批按风险评审，必要时转人工或拒绝。逐次审批逐次确认需批准的操作。无需审批直接执行。切换只影响后续请求。" if zh else
            "Auto review evaluates risk and can ask you or decline an operation. Manual approval asks for each operation requiring approval. "
            "No approval runs operations without requesting approval. Changes apply to future requests only."
        )
        self._set_prompt_hint()
        self.approve_button.setText("允许本次操作" if zh else "Allow this operation")
        self.reject_button.setText("拒绝" if zh else "Decline")
        self.approval_note.setText("允许仅对本次操作生效。上方审批模式适用于后续请求。" if zh else
                                   "Allow applies only to this operation. The approval mode controls future requests.")

    def _set_prompt_hint(self):
        hint = "询问或描述要在 Slicer 中执行的任务…" if self._response_language == "zh-CN" else "Ask SlicerAgent or describe a Slicer task…"
        self.prompt_edit.setPlaceholderText(hint)

    def _visual_tools_available(self):
        selected = str(self.llm_mode_combo.itemData(self.llm_mode_combo.currentIndex) or "")
        profile = getattr(self, "_model_profiles", {}).get(selected, {})
        return self._vision_enabled and profile.get("image_input") is not False

    def _undo_draft(self, *_args):
        try:
            receipt = self.logic.scene_server.undo_draft()
            self.add_entry("INFO", f"Draft restored · {receipt['draft_voxels']:,} voxels")
        except (RuntimeError, ValueError) as exc:
            slicer.util.warningDisplay(str(exc))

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
        if not busy or not enabled:
            self._vision_enabled = bool(enabled)
            if not enabled:
                try:
                    self.logic.revoke_view_sharing()
                except ServiceError as exc:
                    self._report_view_revocation_error(exc)
            self._update_composer_action()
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

    def _apply_chat_height(self):
        layout = self.chat_card.layout()
        layout.invalidate()
        layout.activate()
        minimum = max(CHAT_MINIMUM_HEIGHT, int(layout.minimumSize().height()))
        self.chat_card.setFixedHeight(max(minimum, self._chat_requested_height))
        self.chat_card.updateGeometry()
        self.layout.invalidate()
        self.layout.activate()

    def _fit_chat_height(self):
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
                top = self.chat_card.mapTo(viewport, qt.QPoint(0, 0)).y() + parent.verticalScrollBar().value
                cases_height = self.cases_panel.widget.sizeHint.height() + self.layout.spacing
                self._chat_requested_height = (int(viewport.height) - max(0, top)
                                               - self.layout.contentsMargins().bottom() - cases_height)
                self._apply_chat_height()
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
        # Keep approval and transcript hints from resizing the source views.
        box.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)
        box.setMinimumWidth(300)
        box.setFixedHeight(CHAT_DEFAULT_HEIGHT)
        layout = qt.QVBoxLayout(box)
        # The viewport sets the height. Long approvals may temporarily need more.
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
        self.approval_mode_combo = qt.QComboBox()
        self.approval_mode_combo.setObjectName("ApprovalModeCombo")
        self.approval_mode_combo.setAccessibleName("Approval mode / 审批模式")
        self.approval_mode_combo.setSizeAdjustPolicy(qt.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.approval_mode_combo.setMinimumContentsLength(4)
        self.approval_mode_combo.setSizePolicy(qt.QSizePolicy.Preferred, qt.QSizePolicy.Fixed)
        for mode, english, _chinese in APPROVAL_MODE_LABELS:
            self.approval_mode_combo.addItem(english, mode)
        self.approval_mode_combo.setCurrentIndex(self.approval_mode_combo.findData(self._approval_mode))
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

    def _build_conversation_card(self):
        box = qt.QFrame()
        box.setObjectName("ChatTranscriptFrame")
        box.setSizePolicy(qt.QSizePolicy.Expanding, qt.QSizePolicy.Expanding)
        layout = qt.QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        self.transcript = qt.QTextBrowser()
        self.transcript.setObjectName("ChatTranscriptView")
        # The transcript can close before Qt delivers a deferred final scroll.
        self._reply_anchor = ""
        self._reply_scroll_timer = qt.QTimer(self.transcript)
        self._reply_scroll_timer.setSingleShot(True)
        self._reply_scroll_timer.connect("timeout()", lambda: self.transcript.scrollToAnchor(self._reply_anchor))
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
        layout = qt.QVBoxLayout(box)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(3)
        status_row = qt.QHBoxLayout()
        status_row.setSpacing(8)
        self.activity_live_label = qt.QLabel("●")
        self.activity_live_label.setObjectName("ChatActivityLive")
        self.activity_text_label = qt.QLabel("Ready")
        self.activity_text_label.setObjectName("ChatActivityText")
        self.activity_text_label.setWordWrap(True)
        status_row.addWidget(self.activity_live_label, 0)
        status_row.addWidget(self.activity_text_label, 1)
        layout.addLayout(status_row)
        self.approval_review_notice = qt.QLabel()
        self.approval_review_notice.setObjectName("ApprovalReviewNotice")
        self.approval_review_notice.setTextFormat(qt.Qt.PlainText)
        self.approval_review_notice.setWordWrap(True)
        self.approval_review_notice.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Preferred)
        self.approval_review_notice.hide()
        layout.addWidget(self.approval_review_notice)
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
        self.approval_review_label = qt.QLabel()
        self.approval_review_label.setObjectName("ApprovalReviewReason")
        self.approval_review_label.setTextFormat(qt.Qt.PlainText)
        self.approval_review_label.setWordWrap(True)
        self.approval_review_label.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Preferred)
        self.approval_review_label.setStyleSheet("color:#FDE68A;font-size:12px;")
        self.approval_review_label.hide()
        layout.addWidget(self.approval_review_label)
        self.target_preview = qt.QLabel()
        self.target_preview.setAlignment(qt.Qt.AlignCenter)
        # Do not let a target thumbnail widen the module dock and invalidate
        # the slice coordinates it is asking the user to approve.
        self.target_preview.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)
        self.target_preview.hide()
        layout.addWidget(self.target_preview)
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
        note = self.approval_note = qt.QLabel("Allow applies only to this operation. The approval mode controls future requests.")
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
            "Ask SlicerAgent"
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

    def _create_undo_icon(self):
        icon = qt.QIcon()
        for mode, color in ((qt.QIcon.Normal, "#CBD5E1"), (qt.QIcon.Disabled, "#70829A")):
            pixmap = qt.QPixmap(40, 40)
            pixmap.setDevicePixelRatio(2.0)
            pixmap.fill(qt.Qt.transparent)
            painter = qt.QPainter(pixmap)
            painter.setRenderHint(qt.QPainter.Antialiasing, True)
            pen = qt.QPen(qt.QColor(color))
            pen.setWidthF(1.7)
            pen.setCapStyle(qt.Qt.RoundCap)
            pen.setJoinStyle(qt.Qt.RoundJoin)
            painter.setPen(pen)
            path = qt.QPainterPath()
            path.moveTo(7, 3)
            path.lineTo(3, 7)
            path.lineTo(7, 11)
            path.moveTo(3, 7)
            path.lineTo(11.5, 7)
            path.cubicTo(18.5, 7, 18.5, 16, 11.5, 16)
            path.lineTo(8, 16)
            painter.drawPath(path)
            painter.end()
            icon.addPixmap(pixmap, mode)
        return icon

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
        idle = not busy and not self._cancel_pending
        server = self.logic.scene_server
        self.undo_draft_button.setEnabled(bool(idle and server and server.can_undo_draft()))
        for name in ("settings_work_mode_combo", "settings_language_combo", "settings_vision_box", "settings_context_combo"):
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
        self._render_approval_review_notice()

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
                vision_enabled=self._visual_tools_available(),
                context_budget_tokens=self._context_budget_tokens,
                approval_mode=self._approval_mode,
            )
        except ServiceError as exc:
            slicer.util.errorDisplay(str(exc))
            return False
        self._approval_mode_error = ""
        self._latest_tool_review = None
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
        self._approval_mode_error = ""
        self._latest_tool_review = None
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
        self._tool_reviews.clear()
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
            if self.logic.scene_server is not None:
                self.logic.scene_server.set_computer_use(False)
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
            visual = self._visual_tools_available()
            try:
                self.logic.configure_scene_access(visual)
            except ServiceError as exc:
                if not self.logic.view_revocation_pending:
                    raise
                # Until revocation succeeds, the old consent cannot enable
                # image tools. Ordinary text and processing still work.
                visual = False
                self.logic.configure_scene_access(False)
                self._report_view_revocation_error(exc)
            mode = "hybrid" if visual else "execute"
            self.logic.send_message(text, mode=mode, work_mode=self._work_mode,
                                    response_language=self._response_language,
                                    vision_enabled=visual,
                                    context_budget_tokens=self._context_budget_tokens,
                                    approval_mode=self._approval_mode)
        except (ServiceError, RuntimeError) as exc:
            if self.logic.scene_server and self.logic.scene_server.computer_enabled:
                self.logic.scene_server.set_computer_use(False)
            if self.logic.approval_mode != self._approval_mode:
                self._show_approval_mode_error(exc)
            slicer.util.errorDisplay(str(exc))
            return
        self._approval_mode_error = ""
        self._latest_tool_review = None
        self._awaiting_response = True
        self._last_event_kind = "message sent"
        self._last_event_at = time.time()
        self._set_stream_status("Streaming", "#ECFDF3", "#065F46", "#86EFAC")
        self._render_runtime_status()
        self.add_entry("ME", text)
        self.prompt_edit.setPlainText("")

    def _report_view_revocation_error(self, exc):
        message = ("图像共享撤回尚未确认。图形工具保持关闭，普通文字和代码任务可继续。" if self._response_language == "zh-CN" else
                   "Revoking image sharing is unconfirmed. Visual tools will remain off while text and code tasks remain available.")
        self.add_entry("ERROR", message + " " + str(exc))

    def on_approval(self, approved: bool, *_signal_args):
        pending = self.pending_approval
        if not pending:
            return
        try:
            self.logic.respond_to_approval(pending, approved)
        except ServiceError as exc:
            slicer.util.errorDisplay(str(exc))
            return
        decision = "approved" if approved else "rejected"
        self.add_entry(
            "SYSTEM",
            f"{pending['type'].capitalize()} '{pending['label']}' {decision}.",
        )
        if pending["type"] == "tool" and pending["id"] in self._tool_reviews:
            review = self._tool_reviews[pending["id"]]
            review["user_decision"] = "allow" if approved else "deny"
            self._latest_tool_review = review
            self._refresh_tool_activity_review(pending["id"])
        self.pending_approval = None
        # Tool rejection still produces a backend tool response and final reply.
        # Only a rejected plan returns immediately to the idle composer.
        self._awaiting_response = bool(approved) or pending["type"] == "tool"
        self._last_event_kind = f"approval {decision}"
        self._last_event_at = time.time()
        if self._awaiting_response:
            self._set_stream_status("Streaming", "#ECFDF3", "#065F46", "#86EFAC")
        else:
            self._set_stream_status("Ready", "#ECFDF3", "#065F46", "#86EFAC")
        self._render_runtime_status()
        self._set_approval_ui("No pending approval.", enabled=False)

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
        return False

    def _show_approval_mode_error(self, exc):
        self._approval_mode_error = (
            ("审批模式同步失败，当前后端模式未确认。发送新请求前会重试。" if self._response_language == "zh-CN" else
             "Approval mode could not be synchronized. The backend mode is unconfirmed. A new request will retry synchronization.")
            + " " + str(exc)
        )
        self.add_entry("ERROR", self._approval_mode_error)
        self._render_chat_activity()

    def _sync_approval_mode_from_toolbar(self, index: int):
        if index < 0:
            return
        mode = str(self.approval_mode_combo.itemData(index) or "")
        if mode not in {item[0] for item in APPROVAL_MODE_LABELS}:
            return
        self._approval_mode = mode
        if self.logic.session is not None:
            try:
                self.logic.set_approval_mode(mode)
            except ServiceError as exc:
                self._show_approval_mode_error(exc)
                return
        self._approval_mode_error = ""
        self._render_chat_activity()

    def _record_tool_review(self, value, call_id="", name=""):
        if not isinstance(value, dict):
            return None
        reviewed_call_id = str(value.get("callId") or value.get("call_id") or call_id or "")
        if call_id and reviewed_call_id != call_id:
            return None
        call_id = reviewed_call_id
        decision = str(value.get("decision") or "")
        if not call_id or decision not in {"allow", "ask", "deny", "error"}:
            return None
        previous = self._tool_reviews.get(call_id, {})
        risk = str(value.get("risk") or "unknown")
        review = {
            "call_id": call_id,
            "name": str(value.get("name") or name or previous.get("name") or "tool"),
            "mode": str(value.get("mode") or previous.get("mode") or "auto"),
            "decision": decision,
            "risk": risk if risk in {"low", "medium", "high", "unknown"} else "unknown",
            "reason": " ".join(str(value.get("reason") or previous.get("reason") or "").split())[:500],
        }
        if "user_decision" in previous:
            review["user_decision"] = previous["user_decision"]
        self._tool_reviews[call_id] = review
        self._latest_tool_review = review
        self._render_approval_review_notice()
        return review

    def _tool_review_text(self, review, *, reason=True, show_name=False):
        if not review:
            return ""
        zh = self._response_language == "zh-CN"
        mode_labels = {mode: chinese if zh else english for mode, english, chinese in APPROVAL_MODE_LABELS}
        decisions = ({"allow": "允许", "ask": "转人工确认", "deny": "拒绝", "error": "评审失败"} if zh else
                     {"allow": "Allowed", "ask": "Human confirmation needed", "deny": "Denied", "error": "Review failed"})
        risks = ({"low": "低风险", "medium": "中风险", "high": "高风险", "unknown": "风险未知"} if zh else
                 {"low": "Low risk", "medium": "Medium risk", "high": "High risk", "unknown": "Unknown risk"})
        parts = [mode_labels.get(review.get("mode"), "审批" if zh else "Approval"),
                 decisions[review["decision"]], risks[review["risk"]]]
        if show_name:
            parts.append(review["name"])
        if review.get("user_decision"):
            allowed = review["user_decision"] == "allow"
            parts.append(("你已允许" if allowed else "你已拒绝") if zh else ("You allowed" if allowed else "You declined"))
        text = " · ".join(parts)
        if reason and review.get("reason"):
            text += "\n" + review["reason"]
        return text

    def _render_approval_review_notice(self):
        if not hasattr(self, "approval_review_notice"):
            return
        review = self._latest_tool_review
        pending = self.pending_approval
        shown_in_card = review and pending and pending["type"] == "tool" and pending["id"] == review["call_id"]
        full_text = self._approval_mode_error or ("" if shown_in_card else self._tool_review_text(review, show_name=True))
        color = "#FCA5A5" if self._approval_mode_error else {
            "allow": "#86EFAC", "ask": "#FBBF24", "deny": "#FCA5A5", "error": "#FCA5A5",
        }.get(review["decision"] if review else "", "#94A3B8")
        displayed = full_text if len(full_text) <= 220 else full_text[:217].rstrip() + "…"
        if self.approval_review_notice.text != displayed:
            self.approval_review_notice.setText(displayed)
            self.approval_review_notice.setToolTip(full_text)
        style = f"color:{color};font-size:11px;"
        if self.approval_review_notice.styleSheet != style:
            self.approval_review_notice.setStyleSheet(style)
        self.approval_review_notice.setVisible(bool(displayed))

    def _refresh_tool_activity_review(self, call_id):
        index = self._tool_activity_by_call.get(call_id)
        if index is not None and index < len(self.transcript_entries):
            entry = self.transcript_entries[index]
            self._upsert_tool_activity(call_id, entry["tool_text"], entry["tool_summary"])

    def _clear_resolved_tool_approval(self, call_id):
        pending = self.pending_approval
        if pending and pending["type"] == "tool" and pending["id"] == call_id:
            self.pending_approval = None
            self._awaiting_response = True
            self._set_approval_ui("No pending approval.", enabled=False)

    def _apply_workspace_folder(self, path):
        workspace = Path(path).expanduser().resolve(strict=True)
        if not workspace.is_dir() or workspace == Path(workspace.anchor):
            raise ValueError("Choose a workspace folder other than the filesystem root.")
        os.environ["MRI_AGENT_WORKSPACE"] = str(workspace)
        os.environ["MRI_AGENT_FILE_ROOTS"] = str(workspace)
        os.environ["DMRI_DEFAULT_WORKSPACE"] = str(workspace)
        return workspace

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
                self._reply_anchor = f"message-{reply_index}"
                self._reply_scroll_timer.start(0)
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
        if kind == "tool_review":
            review = self._record_tool_review(payload.get("value"))
            if review is None:
                return
            call_id, name = review["call_id"], review["name"]
            if call_id in self._tool_activity_by_call:
                self._refresh_tool_activity_review(call_id)
            else:
                status = {"allow": "Review allowed", "ask": "Awaiting approval",
                          "deny": "Rejected", "error": "Failed"}[review["decision"]]
                self._upsert_tool_activity(call_id, f"Tool: {name}", f"{status} · {tool_activity(name, {})}")
            if self.pending_approval and self.pending_approval["type"] == "tool" and self.pending_approval["id"] == call_id:
                if review["decision"] == "deny":
                    self._clear_resolved_tool_approval(call_id)
                else:
                    self._set_approval_review_reason(review)
                    self._update_approval_layout()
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
            return
        if kind in {"tool_call_request", "tool_call"}:
            value = payload.get("value", {})
            call_id = value.get("callId") or value.get("call_id") or ""
            name = value.get("name", "tool")
            args = value.get("args") or {}
            action = tool_activity(name, args)
            share_views = name == "share_slicer_views"
            if share_views:
                action = "共享 Slicer 视图" if self._response_language == "zh-CN" else "Share Slicer views"
            self._tool_activity_labels[call_id] = action
            is_stage = name in {"execute_stage", "execute_slicer_stage"}
            preview, details = tool_review(name, args)
            review = self._record_tool_review(value.get("review"), call_id, name) or self._tool_reviews.get(call_id)
            if review and review["decision"] == "deny":
                self._upsert_tool_activity(call_id, f"Tool: {name}\n\n{details}", f"Rejected · {action}")
                return
            self.pending_approval = {"type": "tool", "id": call_id, "label": action, "name": name}
            self._awaiting_response = False
            banner = "Allow this processing stage?" if is_stage else "Allow this operation?"
            if self._response_language == "zh-CN":
                banner = "允许执行此阶段？" if is_stage else "允许本次操作？"
            if share_views:
                model = str(self.llm_mode_combo.currentText)
                if self._response_language == "zh-CN":
                    banner = "允许本次会话按需共享 Slicer 视图？"
                    preview = (f"允许后，本次会话在任务需要时可将所请求的 Slicer 视图、截图或图像发送给当前模型 {model}。\n\n"
                               "图像可能含文字标记或面部特征，请使用公开或已脱敏的数据。"
                               "Slicer Python、Shell 和文件操作仍按所选审批模式执行，可能修改场景或文件。")
                else:
                    banner = "Allow Slicer view sharing for this session?"
                    preview = (f"When needed in this session, the requested Slicer views, screenshots or images may be sent to {model}.\n\n"
                               "Images may contain labels or facial features. Use public or de-identified data. "
                               "Slicer Python, shell and file tools follow the selected approval mode and may modify the scene or files.")
            target = None
            targets = ("keep_component", "paint", "erase", "polygon", "erase_polygon")
            if ((name == "slicer_edit" and args.get("action") in targets
                    or name == "slicer_grow" and args.get("stage") in ("preview", "apply", "refine")
                    or name == "slicer_batch" and isinstance(args.get("steps"), list)
                    and any(isinstance(step, dict) and step.get("action") in targets for step in args["steps"]))
                    and self.logic.scene_server):
                try:
                    view, target = self.logic.scene_server.target_preview(args)
                    banner = (f"请核对 {view} 视图中的目标位置" if self._response_language == "zh-CN"
                              else f"Review the proposed target in {view}")
                    if name == "slicer_grow":
                        zh = self._response_language == "zh-CN"
                        status = self.logic.scene_server.growth_summary()
                        local = (args.get("scope") or status.get("scope")) == "local_3d"
                        scope = (("局部三维" if local else "当前层") if zh else
                                 ("local 3D" if local else "current slice"))
                        if args.get("stage") == "apply":
                            count = status["candidate_voxels"]
                            preview = (f"{scope}候选共 {count:,} 个体素。并入草稿后可撤销。" if zh else
                                       f"Add {scope} candidate ({count:,} voxels) to the draft. One undo.")
                        else:
                            if args.get("foreground") or args.get("background"):
                                banner = ("绿色为目标，红色为背景" if zh else
                                          "Green target seeds, red background seeds")
                            preview = (f"用 Grow from seeds 生成{scope}预览。草稿保持不变。" if zh else
                                       f"Preview Grow from seeds on {scope}. No draft change.")
                except (KeyError, ValueError, RuntimeError, TypeError, AttributeError):
                    banner = ("目标预览不可用，请拒绝并重新观察。" if self._response_language == "zh-CN"
                              else "Target preview unavailable. Decline and ask for a new view.")
            self._set_approval_ui(
                banner,
                enabled=True,
                summary=preview,
                details=details,
                target=target,
                review=review,
                share_views=share_views,
            )
            if is_stage and details:
                self.add_entry("PLAN", details, summary=f"Plan · {preview}")
            self._upsert_tool_activity(call_id, f"Tool: {name}\n\n{details}", f"Awaiting approval · {action}")
            return
        if kind == "tool_call_start":
            value = payload.get("value", {})
            call_id = value.get("callId") or value.get("call_id") or ""
            name = value.get("name", "tool")
            args = value.get("args") or {}
            action = tool_activity(name, args)
            self._tool_activity_labels[call_id] = action
            self._clear_resolved_tool_approval(call_id)
            details = f"Tool: {name}\n\nArguments:\n{self._compact_json(args)}"
            self._upsert_tool_activity(call_id, details, f"Running · {action}")
            return
        if kind in {"tool_call_response", "tool_response"}:
            value = payload.get("value", {})
            output = value.get("output", "")
            name = value.get("name", "tool")
            call_id = value.get("callId") or value.get("call_id") or ""
            self._clear_resolved_tool_approval(call_id)
            action = self._tool_activity_labels.pop(call_id, tool_activity(name, {}))
            output_paths = [str(path) for path in value.get("output_paths") or []]
            extra = ""
            if output_paths:
                extra = "\n\nOutputs:\n" + "\n".join(output_paths)
            body = output.strip() if isinstance(output, str) else self._compact_json(output)
            if len(body) > 6000:
                body = body[:6000] + "\n[Output preview truncated in UI]"
            outcome = tool_outcome(output)
            review = self._tool_reviews.get(call_id)
            if review and review["decision"] == "deny":
                outcome = "Rejected"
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
        review = self._tool_reviews.get(call_id)
        rendered_text = text
        rendered_summary = summary
        if review:
            rendered_text += "\n\n" + self._tool_review_text(review)
            rendered_summary += " · " + self._tool_review_text(review, reason=False)
        index = self._tool_activity_by_call.get(call_id)
        if index is None or index >= len(self.transcript_entries):
            index = self.add_entry("TOOL", rendered_text, summary=rendered_summary)
            if call_id and index is not None:
                self._tool_activity_by_call[call_id] = index
                self.transcript_entries[index].update(tool_text=text, tool_summary=summary)
            return
        self.transcript_entries[index].update(text=rendered_text, summary=rendered_summary,
                                              tool_text=text, tool_summary=summary)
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
            chinese=self._response_language == "zh-CN",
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

    def _set_approval_review_reason(self, review):
        text = self._tool_review_text(review)
        self.approval_review_label.setText(text)
        self.approval_review_label.setVisible(bool(text))

    def _set_approval_ui(self, label: str, enabled: bool, summary: str = "", details: str = "", target=None, review=None, share_views=False):
        self.approval_label.text = label
        self._set_approval_review_reason(review if enabled else None)
        zh = self._response_language == "zh-CN"
        if share_views:
            self.approve_button.setText("允许本次会话共享" if zh else "Allow for this session")
            self.reject_button.setText("不允许共享" if zh else "Decline sharing")
            self.approval_note.setText("关闭视觉输入或结束会话后停止共享。所有审批模式均须单独确认共享。" if zh else
                                       "Turn off visual input or end the session to stop sharing. This confirmation is required in every approval mode.")
        else:
            self.approve_button.setText("允许本次操作" if zh else "Allow this operation")
            self.reject_button.setText("拒绝" if zh else "Decline")
            self.approval_note.setText("允许仅对本次操作生效。上方审批模式适用于后续请求。" if zh else
                                       "Allow applies only to this operation. The approval mode controls future requests.")
        self.target_preview.clear()
        if target is not None:
            self.target_preview.setPixmap(target)
        self.target_preview.setVisible(target is not None)
        self.approval_note.setVisible(target is None)
        self.approval_summary_label.setMinimumHeight(68 if target is not None else 200)
        self.approval_summary_label.setMaximumHeight(68 if target is not None else 280)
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
