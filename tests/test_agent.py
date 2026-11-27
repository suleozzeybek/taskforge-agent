"""Agent loop tests with a scripted fake client (no network, no cost)."""

import copy
import json
from datetime import date
from types import SimpleNamespace as NS

import anthropic
import httpx2
import pytest

from taskforge.agent import AGENT_RESULT_FORMAT, run
from taskforge.schemas import AgentResult, Outcome
from taskforge.storage import TaskStore


def text(t):
    return NS(type="text", text=t)


def tool(id_, name, input_):
    return NS(type="tool_use", id=id_, name=name, input=input_)


def reply(stop_reason, *content):
    return NS(stop_reason=stop_reason, content=list(content))


def final(summary, outcome="success"):
    return reply("end_turn", text(json.dumps({"outcome": outcome, "summary": summary})))


class FakeClient:
    """Returns scripted responses in order and records every request."""

    def __init__(self, *responses):
        self._responses = list(responses)
        self.requests = []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        r = self._responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "tasks.json", allowed_dir=tmp_path)


TODAY = date(2026, 11, 27)


# --- Happy path ---

def test_add_task_flow(store):
    client = FakeClient(
        reply("tool_use", text("Ekliyorum."), tool("t1", "add_task", {"title": "Rapor", "priority": "high", "due": "2026-11-28"})),
        final("Görev eklendi."),
    )
    r = run("yarın için yüksek öncelikli rapor görevi ekle", store, client, TODAY)

    assert r.status == "ok"
    assert r.result == AgentResult(outcome=Outcome.SUCCESS, summary="Görev eklendi.")
    assert (r.turns, r.retries, r.error) == (2, 0, None)
    assert [(c.name, c.ok) for c in r.tool_calls] == [("add_task", True)]
    assert store.load()[0].title == "Rapor"

    first = client.requests[0]
    assert first["model"] == "claude-opus-5-5"
    assert "2026-11-27" in first["system"]
    assert [t["name"] for t in first["tools"]] == ["add_task", "list_tasks", "complete_task"]
    assert first["output_config"]["format"] == AGENT_RESULT_FORMAT

    tool_result = client.requests[1]["messages"][-1]["content"][0]
    assert tool_result["tool_use_id"] == "t1"
    assert "is_error" not in tool_result


def test_parallel_tool_calls_return_in_one_message(store):
    client = FakeClient(
        reply("tool_use", tool("a", "add_task", {"title": "a"}), tool("b", "add_task", {"title": "b"})),
        final("İkisi eklendi."),
    )
    run("a ve b ekle", store, client, TODAY)
    last = client.requests[1]["messages"][-1]
    assert last["role"] == "user"
    assert [r["tool_use_id"] for r in last["content"]] == ["a", "b"]
    assert len(store.load()) == 2


# --- Self-healing: tool errors ---

def test_tool_error_goes_back_to_model_and_it_recovers(store):
    client = FakeClient(
        reply("tool_use", tool("t1", "add_task", {"title": "Rapor", "due": "28.11.2026"})),
        reply("tool_use", tool("t2", "add_task", {"title": "Rapor", "due": "2026-11-28"})),
        final("Eklendi."),
    )
    r = run("rapor ekle", store, client, TODAY)

    assert r.status == "ok"
    assert r.retries == 1
    assert [c.ok for c in r.tool_calls] == [False, True]
    err = client.requests[1]["messages"][-1]["content"][0]
    assert err["is_error"] is True
    assert "due" in err["content"] and "YYYY-MM-DD" in err["content"]
    assert len(store.load()) == 1


def test_tool_error_for_unknown_id(store):
    client = FakeClient(
        reply("tool_use", tool("t1", "complete_task", {"id": 7})),
        final("7 numaralı görev yok.", "failed"),
    )
    r = run("7'yi bitir", store, client, TODAY)
    err = client.requests[1]["messages"][-1]["content"][0]
    assert err["is_error"] is True and "no task with id 7" in err["content"]
    assert r.status == "ok" and r.result.outcome is Outcome.FAILED and r.retries == 1


def test_stops_when_tool_retries_exceed_limit(store):
    bad = {"title": "x", "priority": "urgent"}
    client = FakeClient(*[reply("tool_use", tool(f"t{i}", "add_task", bad)) for i in range(3)])
    r = run("ekle", store, client, TODAY, max_retries=2)

    assert r.status == "failed"
    assert r.retries == 3 and r.turns == 3
    assert "retry limit" in r.error and "priority" in r.error
    assert not store.path.exists()


def test_retry_limit_counts_parallel_errors(store):
    client = FakeClient(
        reply("tool_use", tool("a", "complete_task", {"id": 1}), tool("b", "complete_task", {"id": 2})),
    )
    r = run("bitir", store, client, TODAY, max_retries=1)
    assert r.status == "failed" and r.retries == 2 and r.turns == 1


# --- Self-healing: final answer validation ---

@pytest.mark.parametrize("bad_text", [
    "Tamamlandı!",                                    # not JSON
    '{"outcome": "done", "summary": "ok"}',           # bad enum
    '{"outcome": "success", "summary": ""}',          # empty summary
    '{"outcome": "success"}',                         # missing field
])
def test_invalid_final_answer_is_retried(store, bad_text):
    client = FakeClient(reply("end_turn", text(bad_text)), final("Liste boş."))
    r = run("listele", store, client, TODAY)

    assert r.status == "ok" and r.retries == 1 and r.turns == 2
    assert r.result.summary == "Liste boş."
    feedback = client.requests[1]["messages"][-1]
    assert feedback["role"] == "user" and "not valid AgentResult JSON" in feedback["content"]
    assert client.requests[1]["messages"][-2]["role"] == "assistant"


def test_invalid_final_answer_hits_retry_limit(store):
    client = FakeClient(*[reply("end_turn", text("nope")) for _ in range(2)])
    r = run("listele", store, client, TODAY, max_retries=1)
    assert r.status == "failed" and r.retries == 2 and r.result is None
    assert "not valid AgentResult JSON" in r.error


# --- Fatal errors: stop at once, do not ask the model ---

def test_corrupt_task_file_is_fatal(store):
    store.path.write_text("not json", "utf-8")
    client = FakeClient(reply("tool_use", tool("t1", "list_tasks", {})))
    r = run("listele", store, client, TODAY)
    assert r.status == "error" and "invalid" in r.error
    assert len(client.requests) == 1 and r.retries == 0


def test_api_error_is_fatal(store):
    err = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    r = run("listele", store, FakeClient(err), TODAY)
    assert r.status == "error" and "Claude API error" in r.error


# --- Other stops ---

def test_stops_at_max_turns(store):
    client = FakeClient(*[reply("tool_use", tool(f"t{i}", "list_tasks", {})) for i in range(3)])
    r = run("listele", store, client, TODAY, max_turns=3)
    assert r.status == "max_turns" and r.turns == 3 and len(r.tool_calls) == 3


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_non_tool_stop_reasons(store, stop):
    r = run("x", store, FakeClient(reply(stop, text("..."))), TODAY)
    assert r.status == stop and r.result is None and r.tool_calls == []


def test_result_format_matches_schema():
    schema = AGENT_RESULT_FORMAT["schema"]
    assert set(schema["properties"]) == set(AgentResult.model_fields)
    assert schema["properties"]["outcome"]["enum"] == [o.value for o in Outcome]
