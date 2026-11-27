import json

import pytest

from taskforge.cli import main
from taskforge.storage import TaskStore
from test_agent import FakeClient, final, reply, tool


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "tasks.json", allowed_dir=tmp_path)


def test_success_report_and_trace(store, capsys):
    client = FakeClient(
        reply("tool_use", tool("t1", "add_task", {"title": "Rapor", "priority": "high", "due": "28.11.2026"})),
        reply("tool_use", tool("t2", "add_task", {"title": "Rapor", "priority": "high", "due": "2026-11-28"})),
        final("Rapor görevi eklendi."),
    )
    code = main(["rapor ekle"], client=client, store=store)
    out = capsys.readouterr().out

    assert code == 0
    assert "Durum: ok (3 tur, 1 düzeltme denemesi)" in out
    assert "Sonuç: success — Rapor görevi eklendi." in out
    assert "1. ✗ add_task" in out and "YYYY-MM-DD" in out
    assert "2. ✓ add_task" in out
    assert "Görev listesi (1):" in out
    assert "[ ] #1   high   2026-11-28  Rapor" in out

    lines = (store.allowed_dir / "trace.jsonl").read_text("utf-8").splitlines()
    rec = json.loads(lines[0])
    assert rec["request"] == "rapor ekle"
    assert rec["status"] == "ok" and rec["retries"] == 1
    assert rec["result"] == {"outcome": "success", "summary": "Rapor görevi eklendi."}
    assert [c["ok"] for c in rec["tool_calls"]] == [False, True]


def test_trace_appends(store, capsys):
    for _ in range(2):
        main(["listele"], client=FakeClient(final("Boş.")), store=store)
    assert len((store.allowed_dir / "trace.jsonl").read_text("utf-8").splitlines()) == 2


def test_failed_run_exit_code_and_error(store, capsys):
    bad = {"title": "x", "priority": "urgent"}
    client = FakeClient(*[reply("tool_use", tool(f"t{i}", "add_task", bad)) for i in range(2)])
    code = main(["ekle", "--max-retries", "1"], client=client, store=store)
    out = capsys.readouterr().out
    assert code == 1
    assert "Durum: failed" in out and "Hata: retry limit reached" in out
    assert "(boş)" in out


def test_corrupt_file_report(store, capsys):
    store.path.write_text("not json", "utf-8")
    code = main(["listele"], client=FakeClient(reply("tool_use", tool("t1", "list_tasks", {}))), store=store)
    out = capsys.readouterr().out
    assert code == 1
    assert "Durum: error" in out and "Görev listesi" not in out


def test_missing_credentials(store, capsys, monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["listele"], store=store) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err
