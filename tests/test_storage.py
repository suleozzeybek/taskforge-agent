import json

import pytest
from pydantic import ValidationError

from taskforge.schemas import Priority, Task
from taskforge.storage import DEFAULT_PATH, CorruptTaskFileError, PathNotAllowedError, TaskStore


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "tasks.json", allowed_dir=tmp_path)


def test_missing_file_returns_empty(store):
    assert store.load() == []


def test_save_then_load_roundtrip(store):
    tasks = [
        Task(id=1, title="Rapor", priority="high", due="2026-11-28"),
        Task(id=2, title="Not al"),
    ]
    store.save(tasks)
    assert store.load() == tasks
    raw = json.loads(store.path.read_text("utf-8"))
    assert raw["tasks"][0] == {
        "id": 1, "title": "Rapor", "priority": "high", "due": "2026-11-28", "status": "open",
    }
    assert store.load()[0].priority is Priority.HIGH


def test_save_leaves_no_temp_file(store):
    store.save([Task(id=1, title="x")])
    assert [p.name for p in store.path.parent.iterdir()] == ["tasks.json"]


def test_save_rejects_duplicate_ids_and_keeps_old_file(store):
    store.save([Task(id=1, title="eski")])
    with pytest.raises(ValidationError):
        store.save([Task(id=1, title="a"), Task(id=1, title="b")])
    assert store.load() == [Task(id=1, title="eski")]


@pytest.mark.parametrize("content", [
    '{"tasks": [{"id": 1, "title": "x", "priority": "urgent"}]}',
    '{"tasks": [{"id": 1, "title": "x", "due": "28/11/2026"}]}',
    '{"items": []}',
    "not json",
])
def test_load_rejects_corrupt_file(store, content):
    store.path.write_text(content, "utf-8")
    with pytest.raises(CorruptTaskFileError):
        store.load()


# --- Path boundary ---

def test_default_path_is_allowed():
    TaskStore()  # data/tasks.json inside data/
    assert DEFAULT_PATH.name == "tasks.json"


@pytest.mark.parametrize("rel", ["../tasks.json", "sub/../../tasks.json", "tasks.txt", "tasks"])
def test_rejects_paths_outside_dir_or_not_json(tmp_path, rel):
    allowed = tmp_path / "data"
    allowed.mkdir()
    with pytest.raises(PathNotAllowedError):
        TaskStore(allowed / rel, allowed_dir=allowed)


def test_rejects_absolute_path_elsewhere(tmp_path):
    allowed = tmp_path / "data"
    allowed.mkdir()
    with pytest.raises(PathNotAllowedError):
        TaskStore(tmp_path / "other" / "tasks.json", allowed_dir=allowed)


def test_allows_subdirectory(tmp_path):
    store = TaskStore(tmp_path / "sub" / "tasks.json", allowed_dir=tmp_path)
    store.save([Task(id=1, title="x")])
    assert store.load() == [Task(id=1, title="x")]


def test_rejects_symlink_pointing_outside(tmp_path):
    allowed = tmp_path / "data"
    allowed.mkdir()
    outside = tmp_path / "secret.json"
    outside.write_text('{"tasks": []}', "utf-8")
    (allowed / "tasks.json").symlink_to(outside)
    with pytest.raises(PathNotAllowedError):
        TaskStore(allowed / "tasks.json", allowed_dir=allowed)


def test_symlink_created_after_init_is_caught(tmp_path):
    allowed = tmp_path / "data"
    allowed.mkdir()
    outside = tmp_path / "secret.json"
    outside.write_text('{"tasks": []}', "utf-8")
    store = TaskStore(allowed / "tasks.json", allowed_dir=allowed)
    (allowed / "tasks.json").symlink_to(outside)
    with pytest.raises(PathNotAllowedError):
        store.load()
    with pytest.raises(PathNotAllowedError):
        store.save([Task(id=1, title="x")])
    assert outside.read_text("utf-8") == '{"tasks": []}'
