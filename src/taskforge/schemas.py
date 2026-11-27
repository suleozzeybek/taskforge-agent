"""Strict data schemas for tasks stored in tasks.json."""

import re
from datetime import date
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_iso_date(value: object) -> object:
    """Accept only 'YYYY-MM-DD' strings (or date objects)."""
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not _ISO_DATE.match(value):
        raise ValueError("date must be in YYYY-MM-DD format")
    return date.fromisoformat(value)  # also rejects impossible dates like 2026-02-30


IsoDate = Annotated[date, BeforeValidator(_parse_iso_date)]


class Priority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Status(str, Enum):
    OPEN = "open"
    DONE = "done"


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=200)
    priority: Priority = Priority.MEDIUM
    due: IsoDate | None = None
    status: Status = Status.OPEN


class TaskFile(BaseModel):
    """Top-level shape of tasks.json."""

    model_config = ConfigDict(extra="forbid")

    tasks: list[Task] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> "TaskFile":
        ids = [t.id for t in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("task ids must be unique")
        return self


class Outcome(str, Enum):
    SUCCESS = "success"
    PARTIAL = "partial"
    FAILED = "failed"


class AgentResult(BaseModel):
    """Final answer the model must return (as JSON) when it is done."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    outcome: Outcome
    summary: str = Field(min_length=1, max_length=1000)
