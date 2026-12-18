"""Issue #571: in Agent mode a tool that raises returns an error to the model
instead of ending the turn."""

import asyncio
import contextlib
from unittest.mock import Mock

import pytest

import notebook_intelligence.api as api
from notebook_intelligence.api import (
    ChatParticipant,
    ChatRequest,
    UICommandCancelledError,
    UserInputCancelledError,
)

calls = []


@api.auto_approve
@api.tool
async def run_cell(cell_index: int, **args) -> str:
    """Runs a cell.

    Args:
        cell_index: Zero based cell index
    """
    calls.append(cell_index)
    return f"ran cell {cell_index}"


def _raising_tool(error):
    @api.auto_approve
    @api.tool
    async def save_notebook(**args) -> str:
        """Saves the notebook."""
        raise error

    return save_notebook


class _Participant(ChatParticipant):
    def __init__(self, tools):
        self._tools = tools

    @property
    def tools(self):
        return self._tools


def _tool_call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def _completion(message):
    return {"choices": [{"message": message}]}


def _run(tools, tool_calls, completions=None):
    calls.clear()
    chat_model = Mock()
    chat_model.completions = Mock(
        side_effect=completions
        or [
            _completion({"role": "assistant", "content": "", "tool_calls": tool_calls}),
            _completion({"role": "assistant", "content": "done"}),
        ]
    )
    request = ChatRequest(
        host=Mock(chat_model=chat_model),
        chat_history=[{"role": "user", "content": "run it"}],
        cancel_token=Mock(is_cancel_requested=False),
    )
    response = Mock(message_id="m1")
    asyncio.run(
        _Participant(tools).handle_chat_request_with_tools(request, response, {})
    )
    return chat_model, response


def _streamed_text(response):
    return " ".join(str(call.args[0].content) for call in response.stream.call_args_list)


def _tool_results(chat_model):
    messages = chat_model.completions.call_args_list[-1].args[0]
    return [m for m in messages if m.get("role") == "tool"]


def test_missing_argument_is_returned_to_the_model():
    chat_model, response = _run([run_cell], [_tool_call("c1", "run_cell", "{}")])

    assert chat_model.completions.call_count == 2
    [result] = _tool_results(chat_model)
    assert result["tool_call_id"] == "c1"
    assert result["content"].startswith("Error: TypeError: ")
    assert "cell_index" in result["content"]
    assert "Oops" not in _streamed_text(response)
    response.finish.assert_called_once()


def test_later_tool_calls_in_the_round_are_skipped_after_an_error():
    chat_model, _ = _run(
        [run_cell],
        [
            _tool_call("c1", "run_cell", "{}"),
            _tool_call("c2", "run_cell", '{"cell_index": 3}'),
            _tool_call("c3", "run_cell", '{"cell_index": 4}'),
        ],
    )

    results = _tool_results(chat_model)
    assert [r["tool_call_id"] for r in results] == ["c1", "c2", "c3"]
    assert results[0]["content"].startswith("Error: TypeError: ")
    assert results[1]["content"] == api.SKIPPED_TOOL_CALL_RESULT
    assert results[2]["content"] == api.SKIPPED_TOOL_CALL_RESULT
    assert calls == []
    assert chat_model.completions.call_count == 2


def test_calls_before_the_error_still_run():
    chat_model, _ = _run(
        [run_cell],
        [
            _tool_call("c1", "run_cell", '{"cell_index": 1}'),
            _tool_call("c2", "run_cell", "{}"),
        ],
    )

    results = _tool_results(chat_model)
    assert results[0]["content"] == "ran cell 1"
    assert results[1]["content"].startswith("Error: TypeError: ")
    assert calls == [1]


def _bad_call(n):
    return _completion(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [_tool_call(f"c{n}", "run_cell", "{}")],
        }
    )


def test_a_tool_that_keeps_failing_ends_the_turn():
    completions = [_bad_call(n) for n in range(10)]
    chat_model, response = _run([run_cell], None, completions=completions)

    assert chat_model.completions.call_count == api.MAX_CONSECUTIVE_FAILED_TOOL_ROUNDS
    assert "tool calls kept failing (run_cell)" in _streamed_text(response)
    response.finish.assert_called_once()


def _good_call(n):
    return _completion(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [_tool_call(f"ok{n}", "run_cell", '{"cell_index": 0}')],
        }
    )


def test_interleaved_good_calls_cannot_dodge_the_cap():
    broken = _raising_tool(ValueError("bad"))
    completions = []
    for n in range(20):
        completions += [_bad_call(n), _good_call(n)]
    # Alternate between two failing tools so both are named.
    for n in range(0, len(completions), 4):
        completions[n] = _completion(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [_tool_call(f"s{n}", "save_notebook", "{}")],
            }
        )
    chat_model, response = _run([run_cell, broken], None, completions=completions)

    # Six failing rounds, with a good round after each of the first five.
    assert chat_model.completions.call_count == 2 * api.MAX_FAILED_TOOL_ROUNDS_PER_TURN - 1
    text = _streamed_text(response)
    assert "tool calls kept failing (save_notebook, run_cell)" in text
    response.finish.assert_called_once()


def test_an_unprintable_error_falls_back_to_its_type():
    class Unprintable(Exception):
        def __str__(self):
            raise RuntimeError("no")

    chat_model, _ = _run(
        [_raising_tool(Unprintable())], [_tool_call("c1", "save_notebook", "{}")]
    )

    [result] = _tool_results(chat_model)
    assert result["content"] == "Error: Unprintable"


def test_a_successful_round_resets_the_failure_count():
    good = _completion(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [_tool_call("ok", "run_cell", '{"cell_index": 0}')],
        }
    )
    completions = [
        _bad_call(1),
        _bad_call(2),
        good,
        _bad_call(3),
        _bad_call(4),
        _completion({"role": "assistant", "content": "done"}),
    ]
    chat_model, response = _run([run_cell], None, completions=completions)

    assert chat_model.completions.call_count == 6
    assert "kept failing" not in _streamed_text(response)
    response.finish.assert_called_once()


def test_long_error_text_is_truncated():
    tool = _raising_tool(RuntimeError("x" * 10000))

    chat_model, _ = _run([tool], [_tool_call("c1", "save_notebook", "{}")])

    [result] = _tool_results(chat_model)
    assert result["content"].endswith(" ... [truncated]")
    assert len(result["content"]) == api.MAX_TOOL_ERROR_CHARS + len(" ... [truncated]")


class _Turn:
    def __init__(self, fail_on_close=False):
        self.fail_on_close = fail_on_close
        self.span_errors = []

    @contextlib.contextmanager
    def span(self, name, **attrs):
        try:
            yield
        except BaseException as error:
            self.span_errors.append(error)
            raise
        if self.fail_on_close:
            raise RuntimeError("span close failed")


def test_tool_error_marks_its_span_failed(monkeypatch):
    turn = _Turn()
    monkeypatch.setattr(api.perf, "get_turn", lambda message_id: turn)

    chat_model, _ = _run([run_cell], [_tool_call("c1", "run_cell", "{}")])

    assert len(turn.span_errors) == 1
    assert _tool_results(chat_model)[0]["content"].startswith("Error: TypeError: ")


def test_a_span_error_is_not_reported_as_a_tool_failure(monkeypatch):
    monkeypatch.setattr(
        api.perf, "get_turn", lambda message_id: _Turn(fail_on_close=True)
    )

    chat_model, response = _run(
        [run_cell], [_tool_call("c1", "run_cell", '{"cell_index": 0}')]
    )

    assert chat_model.completions.call_count == 1
    assert "Oops" in _streamed_text(response)


def test_error_text_is_redacted(monkeypatch):
    monkeypatch.delenv("NBI_DISABLE_OUTPUT_SCRUB", raising=False)
    # No known credential prefix, so only the env-var pass can catch it.
    secret = "q7Zt0pLm4XvB9nKs2RwY8cHd"
    monkeypatch.setenv("NBI_TEST_API_KEY", secret)
    tool = _raising_tool(RuntimeError(f"auth failed for {secret}"))

    chat_model, _ = _run([tool], [_tool_call("c1", "save_notebook", "{}")])

    [result] = _tool_results(chat_model)
    assert result["content"].startswith("Error: RuntimeError: auth failed for ")
    assert secret not in result["content"]


@pytest.mark.parametrize(
    "error", [UICommandCancelledError("closed"), UserInputCancelledError("stopped")]
)
def test_cancellation_still_ends_the_turn(error):
    chat_model, response = _run(
        [_raising_tool(error)], [_tool_call("c1", "save_notebook", "{}")]
    )

    assert chat_model.completions.call_count == 1
    response.finish.assert_not_called()
    assert "Oops" not in _streamed_text(response)


def test_task_cancellation_propagates():
    with pytest.raises(asyncio.CancelledError):
        _run(
            [_raising_tool(asyncio.CancelledError())],
            [_tool_call("c1", "save_notebook", "{}")],
        )
