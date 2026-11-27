from datetime import date

import pytest
from pydantic import ValidationError

from taskforge.schemas import Priority, Status, Task, TaskFile


def test_valid_task_with_defaults():
    t = Task(id=1, title="  Rapor yaz  ")
    assert t.title == "Rapor yaz"
    assert t.priority is Priority.MEDIUM
    assert t.status is Status.OPEN
    assert t.due is None


def test_valid_due_date():
    assert Task(id=1, title="x", due="2026-11-28").due == date(2026, 11, 28)


@pytest.mark.parametrize("bad", ["28.11.2026", "20261128", "2026-2-3", "2026-02-30", "yarın", 20261128])
def test_rejects_bad_dates(bad):
    with pytest.raises(ValidationError):
        Task(id=1, title="x", due=bad)


@pytest.mark.parametrize("bad", ["urgent", "HIGH", "", 3])
def test_rejects_bad_priority(bad):
    with pytest.raises(ValidationError):
        Task(id=1, title="x", priority=bad)


@pytest.mark.parametrize("kwargs", [
    {"id": 0, "title": "x"},
    {"id": 1, "title": "   "},
    {"id": 1, "title": "x" * 201},
    {"id": 1, "title": "x", "status": "pending"},
    {"id": 1, "title": "x", "tags": ["a"]},  # extra field
])
def test_rejects_invalid_fields(kwargs):
    with pytest.raises(ValidationError):
        Task(**kwargs)


def test_taskfile_rejects_duplicate_ids():
    with pytest.raises(ValidationError):
        TaskFile(tasks=[Task(id=1, title="a"), Task(id=1, title="b")])
