"""Tool functions the agent may call, plus their JSON schemas for the Claude API.

Errors:
- pydantic.ValidationError: tool input breaks the schema.
- ToolError: input is valid but the operation is not possible (e.g. unknown id).
The agent loop (stage 4/5) turns both into is_error tool results.
"""

from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from taskforge.schemas import IsoDate, Priority, Status, Task
from taskforge.storage import TaskStore


class ToolError(Exception):
    """Expected, user-facing tool failure."""


# --- Inputs (the real validation; JSON schemas below only guide the model) ---

class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AddTaskInput(_Input):
    title: str = Field(min_length=1, max_length=200)
    priority: Priority = Priority.MEDIUM
    due: IsoDate | None = None


class ListTasksInput(_Input):
    status: Status | None = None
    priority: Priority | None = None


class CompleteTaskInput(_Input):
    id: int = Field(ge=1)


# --- Functions ---

def add_task(store: TaskStore, inp: AddTaskInput) -> dict[str, Any]:
    tasks = store.load()
    new_id = max((t.id for t in tasks), default=0) + 1
    task = Task(id=new_id, **inp.model_dump())
    store.save([*tasks, task])
    return {"task": task.model_dump(mode="json")}


def list_tasks(store: TaskStore, inp: ListTasksInput) -> dict[str, Any]:
    tasks = [
        t for t in store.load()
        if (inp.status is None or t.status == inp.status)
        and (inp.priority is None or t.priority == inp.priority)
    ]
    return {"count": len(tasks), "tasks": [t.model_dump(mode="json") for t in tasks]}


def complete_task(store: TaskStore, inp: CompleteTaskInput) -> dict[str, Any]:
    tasks = store.load()
    for i, t in enumerate(tasks):
        if t.id == inp.id:
            if t.status is Status.DONE:
                raise ToolError(f"task {inp.id} is already done")
            tasks[i] = t.model_copy(update={"status": Status.DONE})
            store.save(tasks)
            return {"task": tasks[i].model_dump(mode="json")}
    raise ToolError(f"no task with id {inp.id}; call list_tasks to see valid ids")


# --- Registry ---

_PRIORITY = {"type": "string", "enum": [p.value for p in Priority]}
_STATUS = {"type": "string", "enum": [s.value for s in Status]}

_REGISTRY: dict[str, tuple[type[_Input], Callable[[TaskStore, Any], dict[str, Any]]]] = {
    "add_task": (AddTaskInput, add_task),
    "list_tasks": (ListTasksInput, list_tasks),
    "complete_task": (CompleteTaskInput, complete_task),
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "add_task",
        "description": "Add a new task to the local task list. The id is assigned automatically.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Short task title, 1-200 characters."},
                "priority": {**_PRIORITY, "description": "Defaults to medium."},
                "due": {"type": "string", "description": "Due date in YYYY-MM-DD format. Omit if none."},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_tasks",
        "description": "List tasks, optionally filtered by status and/or priority.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"status": _STATUS, "priority": _PRIORITY},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "complete_task",
        "description": "Mark the task with the given id as done.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"id": {"type": "integer", "description": "Task id from list_tasks."}},
            "required": ["id"],
            "additionalProperties": False,
        },
    },
]


def execute(store: TaskStore, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Validate args and run the named tool."""
    if name not in _REGISTRY:
        raise ToolError(f"unknown tool {name!r}; available: {', '.join(_REGISTRY)}")
    model, fn = _REGISTRY[name]
    return fn(store, model.model_validate(args))
