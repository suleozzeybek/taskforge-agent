"""Read/write tasks.json. File access is limited to one .json file inside an allowed directory."""

import os
from pathlib import Path

from pydantic import ValidationError

from taskforge.schemas import Task, TaskFile

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DEFAULT_PATH = DATA_DIR / "tasks.json"


class PathNotAllowedError(Exception):
    """The task file path is outside the allowed directory or not a .json file."""


class CorruptTaskFileError(Exception):
    """tasks.json exists but its content breaks the schema. The model cannot fix this."""


class TaskStore:
    def __init__(self, path: Path = DEFAULT_PATH, allowed_dir: Path = DATA_DIR) -> None:
        self.path = Path(path)
        self.allowed_dir = Path(allowed_dir).resolve()
        self._checked_path()

    def _checked_path(self) -> Path:
        """Resolve the path (following symlinks) and verify it stays inside allowed_dir.

        Called before every read/write, so a symlink created later is caught too.
        """
        resolved = self.path.resolve()
        if resolved.suffix != ".json":
            raise PathNotAllowedError(f"task file must be a .json file: {self.path}")
        if not resolved.is_relative_to(self.allowed_dir):
            raise PathNotAllowedError(f"task file must be inside {self.allowed_dir}: {self.path}")
        return resolved

    def load(self) -> list[Task]:
        """Return all tasks. A missing file means an empty list.

        Raises CorruptTaskFileError if the file content breaks the schema.
        """
        path = self._checked_path()
        if not path.exists():
            return []
        try:
            return TaskFile.model_validate_json(path.read_text("utf-8")).tasks
        except ValidationError as e:
            raise CorruptTaskFileError(f"{path} is invalid ({e.error_count()} error(s)): {e}") from e

    def save(self, tasks: list[Task]) -> None:
        """Validate, then write atomically (temp file + os.replace)."""
        path = self._checked_path()
        data = TaskFile(tasks=tasks).model_dump_json(indent=2)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(data + "\n", "utf-8")
        os.replace(tmp, path)
