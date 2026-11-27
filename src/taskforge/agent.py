"""Agent loop with self-healing.

Recoverable errors go back to the model so it can correct itself:
- tool input that breaks the schema (ValidationError)
- tool operation that is not possible (ToolError)
- final answer that breaks the AgentResult schema
Each one counts as one retry. When retries exceed max_retries, the run stops with status "failed".

Fatal errors stop the run at once, without asking the model:
- corrupt tasks.json, path outside the allowed directory, Claude API errors
"""

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import anthropic
from pydantic import ValidationError

from taskforge.schemas import AgentResult, Outcome
from taskforge.storage import CorruptTaskFileError, PathNotAllowedError, TaskStore
from taskforge.tools import TOOL_DEFINITIONS, ToolError, execute

MODEL = "claude-opus-5-5"
MAX_TOKENS = 16000
MAX_TURNS = 10
MAX_RETRIES = 3

SYSTEM_PROMPT = """\
You manage the user's local task list through the provided tools.
Today is {today}.

- Read and change tasks only through the tools. Never invent task data or ids.
- Convert relative dates ("tomorrow", "next Friday") to YYYY-MM-DD using today's date.
- If a tool returns an error, read it, fix your input, and try again. If you cannot fix it, explain the problem.
- When you are done, return the final answer as JSON with "outcome" and "summary".
  outcome: "success" if the whole request is done, "partial" if only part of it, "failed" if nothing was done.
  summary: in the user's language, short: what you did and the result."""

AGENT_RESULT_FORMAT = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "outcome": {"type": "string", "enum": [o.value for o in Outcome]},
            "summary": {"type": "string"},
        },
        "required": ["outcome", "summary"],
        "additionalProperties": False,
    },
}


@dataclass
class ToolCall:
    name: str
    input: dict[str, Any]
    ok: bool
    output: str


@dataclass
class AgentRun:
    # "ok" | "failed" (retry limit) | "error" (fatal) | "refusal" | "max_tokens" | "max_turns"
    status: str
    turns: int
    retries: int
    result: AgentResult | None = None
    error: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


def _format_validation_error(e: ValidationError) -> str:
    parts = []
    for err in e.errors(include_url=False):
        loc = ".".join(str(x) for x in err["loc"]) or "input"
        parts.append(f"{loc}: {err['msg']}")
    return "invalid input: " + "; ".join(parts)


def _run_tool(store: TaskStore, name: str, args: dict[str, Any]) -> ToolCall:
    """Run one tool. Recoverable errors become a failed ToolCall; fatal errors propagate."""
    try:
        result = execute(store, name, args)
        return ToolCall(name, args, ok=True, output=json.dumps(result, ensure_ascii=False))
    except ValidationError as e:
        return ToolCall(name, args, ok=False, output=_format_validation_error(e))
    except ToolError as e:
        return ToolCall(name, args, ok=False, output=str(e))


def _text_of(response: Any) -> str:
    return "\n".join(b.text for b in response.content if b.type == "text").strip()


def run(
    user_message: str,
    store: TaskStore | None = None,
    client: Any = None,
    today: date | None = None,
    max_turns: int = MAX_TURNS,
    max_retries: int = MAX_RETRIES,
) -> AgentRun:
    if store is None:
        store = TaskStore()
    if client is None:
        client = anthropic.Anthropic()
    system = SYSTEM_PROMPT.format(today=(today or date.today()).isoformat())

    messages: list[dict[str, Any]] = [{"role": "user", "content": user_message}]
    calls: list[ToolCall] = []
    retries = 0

    def stop(status: str, turn: int, **kw: Any) -> AgentRun:
        return AgentRun(status, turn, retries, tool_calls=calls, **kw)

    for turn in range(1, max_turns + 1):
        try:
            response = client.beta.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=system,
                tools=TOOL_DEFINITIONS,
                messages=messages,
                output_config={"effort": "medium", "format": AGENT_RESULT_FORMAT},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as e:
            return stop("error", turn, error=f"Claude API error: {e}")

        if response.stop_reason in ("refusal", "max_tokens"):
            return stop(response.stop_reason, turn, error=_text_of(response) or None)

        # Keep the full assistant content (thinking, tool_use, ...) unchanged.
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "tool_use":
            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                try:
                    call = _run_tool(store, block.name, dict(block.input))
                except (CorruptTaskFileError, PathNotAllowedError) as e:
                    return stop("error", turn, error=str(e))
                calls.append(call)
                result = {"type": "tool_result", "tool_use_id": block.id, "content": call.output}
                if not call.ok:
                    result["is_error"] = True
                    retries += 1
                results.append(result)
            if retries > max_retries:
                last_error = next(c.output for c in reversed(calls) if not c.ok)
                return stop("failed", turn, error=f"retry limit reached; last error: {last_error}")
            # All results go back in one user message.
            messages.append({"role": "user", "content": results})
            continue

        # Final answer: must match AgentResult.
        try:
            return stop("ok", turn, result=AgentResult.model_validate_json(_text_of(response)))
        except ValidationError as e:
            retries += 1
            feedback = "Your final answer is not valid AgentResult JSON. " + _format_validation_error(e)
            if retries > max_retries:
                return stop("failed", turn, error=f"retry limit reached; last error: {feedback}")
            messages.append({"role": "user", "content": feedback + "\nReturn the final answer again as valid JSON."})

    return stop("max_turns", max_turns, error="turn limit reached")
