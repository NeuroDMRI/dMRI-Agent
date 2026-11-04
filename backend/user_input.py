"""Model-independent questions and validated, explicitly submitted decisions."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Iterator

from pydantic import BaseModel, ConfigDict, Field, model_validator


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class QuestionOption(InputModel):
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9_-]+$")
    label: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=300)


class UserQuestion(InputModel):
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9_-]+$")
    question: str = Field(min_length=1, max_length=600)
    options: list[QuestionOption] = Field(default_factory=list, max_length=4)
    recommended_option_id: str = Field(default="", max_length=48)

    @model_validator(mode="after")
    def valid_options(self) -> "UserQuestion":
        ids = [option.id for option in self.options]
        if len(ids) == 1 or len(set(ids)) != len(ids):
            raise ValueError("Use no options or 2–4 options with unique IDs")
        if not self.question.strip() or any(not option.label.strip() for option in self.options):
            raise ValueError("Questions and option labels must not be blank")
        if self.recommended_option_id and self.recommended_option_id not in ids:
            raise ValueError("The recommendation must identify an offered option")
        return self


class QuestionRequest(InputModel):
    questions: list[UserQuestion] = Field(min_length=1, max_length=3)
    reason: str = Field(default="", max_length=600)

    @model_validator(mode="after")
    def unique_questions(self) -> "QuestionRequest":
        ids = [question.id for question in self.questions]
        if len(set(ids)) != len(ids):
            raise ValueError("Question IDs must be unique")
        return self


class QuestionAnswer(InputModel):
    question_id: str = Field(min_length=1, max_length=48)
    option_id: str = Field(default="", max_length=48)
    text: str = Field(default="", max_length=4000)


class UserInputResponse(InputModel):
    request_id: str = Field(min_length=1, max_length=128)
    turn_id: str = Field(min_length=1, max_length=128)
    answers: list[QuestionAnswer] = Field(default_factory=list, max_length=3)
    cancelled: bool = False


def validate_response(request: dict, response: dict) -> dict:
    """Validate at both the service boundary and the waiting agent."""
    result = UserInputResponse.model_validate(response)
    if result.request_id != request.get("request_id") or result.turn_id != request.get("turn_id"):
        raise ValueError("This answer belongs to a different or expired question")
    if result.cancelled:
        if result.answers:
            raise ValueError("A cancelled request cannot contain answers")
        return result.model_dump()
    questions = QuestionRequest.model_validate({key: request[key] for key in ("questions", "reason") if key in request}).questions
    answers = {answer.question_id: answer for answer in result.answers}
    if len(answers) != len(result.answers) or set(answers) != {question.id for question in questions}:
        raise ValueError("Submit exactly one answer for every question")
    for question in questions:
        answer = answers[question.id]
        if answer.option_id and answer.option_id not in {option.id for option in question.options}:
            raise ValueError("An answer refers to an unknown option")
        if not answer.option_id and not answer.text.strip():
            raise ValueError("Choose an option or enter your own answer")
    return result.model_dump()


def decision_text(request: dict, response: dict | None) -> str:
    """Small, self-contained history record; never reinterpret custom text."""
    status = "interrupted; no answer was submitted" if response is None else (
        "cancelled; no choice was authorized" if response.get("cancelled") else "answered"
    )
    lines = [f"User decision ({status}). Scope: {request.get('reason') or 'current task'}. Released work must still be verified."]
    answers = {item["question_id"]: item for item in (response or {}).get("answers", [])}
    for question in request["questions"]:
        lines.append(question["question"])
        answer = answers.get(question["id"], {})
        if answer.get("option_id"):
            option = next(option for option in question["options"] if option["id"] == answer["option_id"])
            lines.append(f"Selected: {option['label']}. {option.get('description', '')}".rstrip())
        if answer.get("text"):
            lines.append("User text: " + answer["text"])
    return "\n".join(lines)


_handler: ContextVar[Callable[[dict], str] | None] = ContextVar("user_input_handler", default=None)


@contextmanager
def user_input_handler(handler: Callable[[dict], str]) -> Iterator[None]:
    token = _handler.set(handler)
    try:
        yield
    finally:
        _handler.reset(token)


def current_user_input_handler() -> Callable[[dict], str] | None:
    return _handler.get()


def request_user_input(questions: list[UserQuestion], reason: str = "") -> str:
    request = QuestionRequest(questions=questions, reason=reason).model_dump()
    handler = _handler.get()
    if handler is None:
        from backend.executor_approval import request_executor_user_input
        return request_executor_user_input(request)
    return handler(request)
