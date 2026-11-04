"""A non-modal question card, independent of the streaming transcript."""
from __future__ import annotations

import qt


class QuestionCard:
    def __init__(self, on_submit):
        self.on_submit = on_submit
        self.request = None
        self.rows = []
        self.submitted = False
        self.widget = qt.QFrame()
        self.widget.setObjectName("UserQuestionCard")
        self.widget.setStyleSheet(
            "QFrame#UserQuestionCard { background:#172235; border:1px solid #34445E; border-radius:7px; }"
            "QLabel { color:#E2E8F0; background:transparent; border:none; }"
            "QRadioButton::indicator { width:12px; height:12px; border:1px solid #94A3B8; border-radius:7px; background:#0F172A; }"
            "QRadioButton::indicator:checked { background:#3B82F6; border:1px solid #93C5FD; }"
        )
        layout = qt.QVBoxLayout(self.widget)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)
        self.scroll = qt.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(qt.QFrame.NoFrame)
        self.scroll.setStyleSheet(
            "QScrollArea { background:#172235; border:none; }"
            "QScrollBar:vertical { background:#172235; width:7px; margin:0; }"
            "QScrollBar::handle:vertical { background:#475569; border-radius:3px; min-height:18px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:none; }"
        )
        self.scroll.viewport().setStyleSheet("background:#172235;")
        self.scroll.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarAlwaysOff)
        self.scroll.setMaximumHeight(230)
        self.scroll.setMinimumHeight(140)
        layout.addWidget(self.scroll)
        footer = qt.QHBoxLayout()
        self.hint = qt.QLabel("Choose an option or write your answer.")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color:#94A3B8;font-size:11px;")
        footer.addWidget(self.hint, 1)
        self.cancel = qt.QPushButton("Stop")
        self.cancel.setObjectName("secondaryButton")
        self.submit = qt.QPushButton("Continue")
        self.cancel.connect("clicked(bool)", lambda *_: self.send(True))
        self.submit.connect("clicked(bool)", lambda *_: self.send(False))
        footer.addWidget(self.cancel)
        footer.addWidget(self.submit)
        layout.addLayout(footer)
        self.widget.hide()

    def show_request(self, request):
        if self.request and self.request["request_id"] == request["request_id"]:
            return  # Reconnect and progress events must not erase typed answers.
        self.request = request
        self.submitted = False
        self.rows = []
        content = qt.QWidget()
        content.setStyleSheet("background:#172235;")
        layout = qt.QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(6)
        for question in request["questions"]:
            title = qt.QLabel(question["question"])
            title.setTextFormat(qt.Qt.PlainText)
            title.setWordWrap(True)
            title.setStyleSheet("font-weight:600;")
            layout.addWidget(title)
            group = qt.QButtonGroup(content)
            buttons = []
            for option in question.get("options", []):
                row = qt.QHBoxLayout()
                row.setSpacing(4)
                button = qt.QRadioButton()
                button.setAccessibleName(option["label"])
                group.addButton(button)
                buttons.append((option["id"], button))
                recommended = " · Recommended" if question.get("recommended_option_id") == option["id"] else ""
                text = option["label"] + recommended
                if option.get("description"):
                    text += " — " + option["description"]
                label = qt.QLabel(text)
                label.setTextFormat(qt.Qt.PlainText)
                label.setWordWrap(True)
                label.setBuddy(button)
                row.addWidget(button, 0, qt.Qt.AlignTop)
                row.addWidget(label, 1)
                layout.addLayout(row)
                button.connect("toggled(bool)", self.update_validity)
            text_input = qt.QLineEdit()
            text_input.setStyleSheet(
                "QLineEdit { color:#E2E8F0; background:#111B2B; border:1px solid #475569; border-radius:5px; padding:5px; selection-background-color:#2563EB; }"
            )
            text_input.setMaxLength(4000)
            text_input.setPlaceholderText("Your own answer or additional details" if buttons else "Your answer")
            text_input.setAccessibleName(question["question"] + " — custom answer")
            text_input.connect("textChanged(QString)", self.update_validity)
            layout.addWidget(text_input)
            self.rows.append((question["id"], group, buttons, text_input))
        layout.addStretch(1)
        self.scroll.setWidget(content)
        self.hint.text = "Choose an option or write your answer."
        self.hint.setToolTip(request.get("reason", ""))
        self.widget.show()
        self.set_submitted(False)

    def answers(self):
        return [{"question_id": question_id,
                 "option_id": next((option_id for option_id, button in buttons if button.checked), ""),
                 "text": str(text_input.text)}
                for question_id, _group, buttons, text_input in self.rows]

    def update_validity(self, *_):
        valid = bool(self.rows) and all(answer["option_id"] or answer["text"].strip() for answer in self.answers())
        self.submit.setEnabled(valid and not self.submitted)

    def set_submitted(self, submitted):
        self.submitted = submitted
        self.scroll.setEnabled(not submitted)
        self.cancel.setEnabled(not submitted)
        self.update_validity()
        if submitted:
            self.hint.text = "Sending your answer…"

    def send(self, cancelled=False):
        if self.request is None or self.submitted:
            return
        answers = [] if cancelled else self.answers()
        if not cancelled and any(not answer["option_id"] and not answer["text"].strip() for answer in answers):
            return
        response = {"request_id": self.request["request_id"], "turn_id": self.request["turn_id"],
                    "answers": answers, "cancelled": cancelled}
        self.set_submitted(True)
        self.on_submit(response)

    def clear(self):
        self.request = None
        self.rows = []
        self.submitted = False
        self.widget.hide()

    def show_error(self, message):
        self.set_submitted(False)
        self.hint.text = message


def answer_summary(request, response):
    if not response or response.get("cancelled"):
        return "Question cancelled. No choice was made."
    questions = {question["id"]: question for question in request["questions"]}
    lines = []
    for answer in response.get("answers", []):
        question = questions[answer["question_id"]]
        selected = next((option["label"] for option in question.get("options", []) if option["id"] == answer.get("option_id")), "")
        text = "; ".join(part for part in [selected, answer.get("text", "")] if part)
        lines.append(question["question"] + "\n" + text)
    return "\n".join(lines)
