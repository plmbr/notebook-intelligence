"""Issue #571: in Agent mode a tool that raises returns an error to the model
instead of ending the turn."""

import asyncio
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


def _run(tools, tool_calls):
    calls.clear()
    chat_model = Mock()
    chat_model.completions = Mock(
        side_effect=[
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


def test_later_tool_calls_still_run_after_an_error():
    chat_model, _ = _run(
        [run_cell],
        [
            _tool_call("c1", "run_cell", "{}"),
            _tool_call("c2", "run_cell", '{"cell_index": 3}'),
        ],
    )

    results = _tool_results(chat_model)
    assert [r["tool_call_id"] for r in results] == ["c1", "c2"]
    assert results[0]["content"].startswith("Error: TypeError: ")
    assert results[1]["content"] == "ran cell 3"
    assert calls == [3]


def test_error_text_is_redacted(monkeypatch):
    secret = "sk-test-0123456789abcdefghij"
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
