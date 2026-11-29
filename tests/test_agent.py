import json
from types import SimpleNamespace
from uuid import uuid4
from groq.types.chat import ChatCompletionChunk
from agent import run_agent


def chunk(delta, finish=None):
    return ChatCompletionChunk(id="test", created=0, model="test", object="chat.completion.chunk",
        choices=[{"index": 0, "delta": delta, "finish_reason": finish}])


class FakeStream:
    def __init__(self, values): self.values = values
    def __enter__(self): return iter(self.values)
    def __exit__(self, *args): pass


class FakeClient:
    def __init__(self, rounds):
        self.rounds = iter(rounds)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        # Snapshot history because the agent subsequently appends tool messages.
        self.requests.append(json.loads(json.dumps(kwargs)))
        return FakeStream(next(self.rounds))


def call_chunks(name, arguments):
    # Groq delivers tool arguments in fragments; confirm reassembly.
    return [chunk({"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                "function": {"name": name, "arguments": arguments[:8]}}]}),
            chunk({"tool_calls": [{"index": 0, "function": {"arguments": arguments[8:]}}]}, "tool_calls")]


def test_fragmented_tool_call_then_token_stream():
    client = FakeClient([call_chunks("calculate", '{"expression":"20 * 5"}'),
                         [chunk({"content": "The result "}), chunk({"content": "is 100."}, "stop")]])
    events = list(run_agent([{"role": "user", "content": "20 times 5?"}], str(uuid4()), client=client))
    assert "".join(e.get("content", "") for e in events) == "The result is 100."
    assert events[-1]["event"] == "done"
    result = client.requests[1]["messages"][-1]
    assert result["role"] == "tool" and result["tool_call_id"] == "call_1"
    assert json.loads(result["content"])["result"] == 100


def test_invalid_tool_arguments_return_error_to_model():
    client = FakeClient([call_chunks("calculate", "{bad json"), [chunk({"content": "Please try again."}, "stop")]])
    events = list(run_agent([{"role": "user", "content": "Calculate"}], str(uuid4()), client=client))
    assert any(e.get("result", {}).get("error") for e in events)
    assert events[-1]["event"] == "done"


def test_repeated_calls_stop_at_budget():
    rounds = [call_chunks("calculate", '{"expression":"1+1"}') for _ in range(6)]
    rounds.append([chunk({"content": "Execution limit reached."}, "stop")])
    client = FakeClient(rounds)
    events = list(run_agent([{"role": "user", "content": "Compute"}], str(uuid4()), client=client))
    assert len(client.requests) == 7
    assert "tools" not in client.requests[-1]
    assert events[-1]["event"] == "done"


def test_missing_key_returns_actionable_error():
    events = list(run_agent([{"role": "user", "content": "Hi"}], str(uuid4())))
    assert "GROQ_API_KEY" in events[0]["message"]
    assert events[-1]["event"] == "done"
