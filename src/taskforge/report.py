"""Human-readable run report and JSONL trace log."""

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from taskforge.agent import AgentRun
from taskforge.schemas import Status, Task

_MAX_OUTPUT = 120


def _short(s: str) -> str:
    return s if len(s) <= _MAX_OUTPUT else s[: _MAX_OUTPUT - 1] + "…"


def format_tasks(tasks: list[Task]) -> list[str]:
    if not tasks:
        return ["  (boş)"]
    return [
        f"  [{'x' if t.status is Status.DONE else ' '}] #{t.id:<3} {t.priority.value:<6} "
        f"{t.due.isoformat() if t.due else '—':<10}  {t.title}"
        for t in tasks
    ]


def format_report(run: AgentRun, tasks: list[Task] | None) -> str:
    lines = [f"Durum: {run.status} ({run.turns} tur, {run.retries} düzeltme denemesi)"]
    if run.result:
        lines.append(f"Sonuç: {run.result.outcome.value} — {run.result.summary}")
    if run.error:
        lines.append(f"Hata: {run.error}")

    lines.append(f"Araç çağrıları ({len(run.tool_calls)}):")
    if not run.tool_calls:
        lines.append("  (yok)")
    for i, c in enumerate(run.tool_calls, 1):
        args = json.dumps(c.input, ensure_ascii=False)
        mark = "✓" if c.ok else "✗"
        tail = "" if c.ok else f" → {_short(c.output)}"
        lines.append(f"  {i}. {mark} {c.name} {args}{tail}")

    if tasks is not None:
        lines.append(f"Görev listesi ({len(tasks)}):")
        lines.extend(format_tasks(tasks))
    return "\n".join(lines)


def write_trace(path: Path, request: str, run: AgentRun) -> None:
    """Append one JSON line per run."""
    record = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "request": request,
        **asdict(run),
        "result": run.result.model_dump(mode="json") if run.result else None,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
