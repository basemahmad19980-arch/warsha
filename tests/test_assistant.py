# The assistant is tested with a fake DeepSeek client, so tests run offline and free.
from openai.types.chat import ChatCompletion

import app.assistant
from tests.conftest import NEW_ORDER


def completion(message):
    return ChatCompletion.model_validate({
        "id": "x", "object": "chat.completion", "created": 0, "model": "fake",
        "choices": [{"index": 0, "finish_reason": "stop", "message": message}]})


def fake_deepseek(replies):
    class FakeClient:
        def __init__(self, **kwargs):
            self.chat = self
            self.completions = self

        async def create(self, **kwargs):
            return completion(replies.pop(0))
    return FakeClient


def tool_call(name, args):
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": "call_1", "type": "function", "function": {"name": name, "arguments": args}}]}


def test_assistant_uses_tools(client, tech, monkeypatch):
    code = client.post("/api/orders", json=NEW_ORDER, headers=tech).json()["code"]
    replies = [
        tool_call("change_status", f'{{"code": "{code}", "status": "diagnosing"}}'),
        {"role": "assistant", "content": f"Done, {code} is now being diagnosed."},
    ]
    monkeypatch.setattr(app.assistant, "AsyncOpenAI", fake_deepseek(replies))

    r = client.post("/api/assistant/chat", headers=tech,
                    json={"messages": [{"role": "user", "content": f"start checking {code}"}]})
    assert r.status_code == 200, r.text
    assert r.json()["actions"][0]["ok"] is True
    assert client.get(f"/api/orders/{code}", headers=tech).json()["status"] == "diagnosing"


def test_assistant_reports_rule_errors(client, tech, monkeypatch):
    code = client.post("/api/orders", json=NEW_ORDER, headers=tech).json()["code"]
    replies = [
        tool_call("change_status", f'{{"code": "{code}", "status": "delivered"}}'),
        {"role": "assistant", "content": "That order must be repaired first."},
    ]
    monkeypatch.setattr(app.assistant, "AsyncOpenAI", fake_deepseek(replies))
    r = client.post("/api/assistant/chat", headers=tech,
                    json={"messages": [{"role": "user", "content": "deliver it"}]})
    assert r.json()["actions"][0]["ok"] is False  # the 409 rule still applies to the AI
