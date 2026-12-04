"""Tests the agent loop with a fake Ollama and a fake GitHub, so no model or network is needed."""
import asyncio

from app.agent import ReviewAgent, parse_json_review

PATCH = "@@ -1,2 +1,3 @@\n def add(a, b):\n-    return a - b\n+    return a + b\n+print(add(1, 2))"
PR = {"number": 1, "title": "Fix add", "body": "", "head": {"sha": "abc"}}
FILES = [{"filename": "calc.py", "status": "modified", "patch": PATCH}]


class FakeGitHub:
    async def get_file(self, owner, repo, path, ref):
        return "def add(a, b):\n    return a + b\nprint(add(1, 2))\n"


def make_agent(replies):
    agent = ReviewAgent(FakeGitHub(), "me", "repo", PR, FILES)
    replies = iter(replies)

    async def fake_chat(messages, use_tools=True):
        return next(replies)

    agent._chat = fake_chat
    return agent


def test_agent_uses_tool_then_submits():
    agent = make_agent([
        {"role": "assistant", "content": "",
         "tool_calls": [{"function": {"name": "read_file", "arguments": {"path": "calc.py"}}}]},
        {"role": "assistant", "content": "",
         "tool_calls": [{"function": {"name": "submit_review", "arguments": {
             "summary": "Looks fine.",
             "comments": [
                 {"path": "calc.py", "line": 3, "severity": "readability", "body": "Remove debug print."},
                 {"path": "calc.py", "line": 99, "severity": "bug", "body": "Not in the diff."},
             ]}}}]},
    ])
    result = asyncio.run(agent.run())
    assert result.summary == "Looks fine."
    assert [c["line"] for c in result.comments] == [3]   # valid diff line -> inline comment
    assert [c["line"] for c in result.dropped] == [99]   # invalid line -> moved to summary
    assert result.steps == 2


def test_agent_accepts_json_text_answer():
    agent = make_agent([
        {"role": "assistant", "content": '```json\n{"summary": "OK", "comments": []}\n```'},
    ])
    result = asyncio.run(agent.run())
    assert result.summary == "OK" and result.comments == []


def test_parse_json_review_rejects_garbage():
    assert parse_json_review("no json here") is None
