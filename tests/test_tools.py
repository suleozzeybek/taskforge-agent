import pytest
from pydantic import ValidationError

from taskforge.storage import TaskStore
from taskforge.tools import _REGISTRY, TOOL_DEFINITIONS, ToolError, execute


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "tasks.json", allowed_dir=tmp_path)


def test_add_task_assigns_incrementing_ids(store):
    a = execute(store, "add_task", {"title": "Rapor", "priority": "high", "due": "2026-11-28"})
    b = execute(store, "add_task", {"title": "Not al"})
    assert a["task"] == {"id": 1, "title": "Rapor", "priority": "high", "due": "2026-11-28", "status": "open"}
    assert b["task"]["id"] == 2
    assert b["task"]["priority"] == "medium"
    assert len(store.load()) == 2


def test_add_task_id_after_gap(store):
    execute(store, "add_task", {"title": "a"})
    execute(store, "add_task", {"title": "b"})
    store.save([t for t in store.load() if t.id == 2])
    assert execute(store, "add_task", {"title": "c"})["task"]["id"] == 3


@pytest.mark.parametrize("args", [
    {},
    {"title": ""},
    {"title": "x", "priority": "urgent"},
    {"title": "x", "due": "yarın"},
    {"title": "x", "id": 5},
])
def test_add_task_invalid_input_does_not_write(store, args):
    with pytest.raises(ValidationError):
        execute(store, "add_task", args)
    assert not store.path.exists()


def test_list_tasks_filters(store):
    execute(store, "add_task", {"title": "a", "priority": "high"})
    execute(store, "add_task", {"title": "b", "priority": "low"})
    execute(store, "add_task", {"title": "c", "priority": "high"})
    execute(store, "complete_task", {"id": 3})

    assert execute(store, "list_tasks", {})["count"] == 3
    assert [t["id"] for t in execute(store, "list_tasks", {"priority": "high"})["tasks"]] == [1, 3]
    assert [t["id"] for t in execute(store, "list_tasks", {"status": "open"})["tasks"]] == [1, 2]
    assert [t["id"] for t in execute(store, "list_tasks", {"status": "done", "priority": "high"})["tasks"]] == [3]


def test_list_tasks_empty_store(store):
    assert execute(store, "list_tasks", {}) == {"count": 0, "tasks": []}


def test_complete_task(store):
    execute(store, "add_task", {"title": "a"})
    assert execute(store, "complete_task", {"id": 1})["task"]["status"] == "done"
    assert store.load()[0].status.value == "done"


def test_complete_unknown_id(store):
    with pytest.raises(ToolError, match="no task with id 9"):
        execute(store, "complete_task", {"id": 9})


def test_complete_already_done(store):
    execute(store, "add_task", {"title": "a"})
    execute(store, "complete_task", {"id": 1})
    with pytest.raises(ToolError, match="already done"):
        execute(store, "complete_task", {"id": 1})


def test_unknown_tool(store):
    with pytest.raises(ToolError, match="unknown tool"):
        execute(store, "delete_everything", {})


def test_definitions_match_input_models():
    """JSON schemas sent to the model must stay in sync with the pydantic inputs."""
    assert [d["name"] for d in TOOL_DEFINITIONS] == list(_REGISTRY)
    for d in TOOL_DEFINITIONS:
        model, _ = _REGISTRY[d["name"]]
        schema = d["input_schema"]
        assert set(schema["properties"]) == set(model.model_fields)
        assert set(schema["required"]) == {n for n, f in model.model_fields.items() if f.is_required()}
        assert schema["additionalProperties"] is False
