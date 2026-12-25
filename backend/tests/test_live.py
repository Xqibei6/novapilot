"""Opt-in checks with synthetic data. Run pytest tests/test_live.py --live."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.agent.tools import code_interpreter

API = "/api/v1"


@pytest.fixture(scope="module")
def client(request):
    if not request.config.getoption("--live"):
        pytest.skip("use --live to call configured external services")
    with TestClient(create_app()) as c:
        yield c


def chat(client, query, tool=None, sid=None):
    r = client.post(f"{API}/chat/stream", json={
        "query": query, "conversation_id": sid, "max_tokens": 720,
        "enabled_tools": [tool] if tool else [], "temperature": 0.1,
    })
    assert r.status_code == 200
    events = []
    for block in r.text.strip().split("\n\n"):
        kind, payload = block.split("\n", 1)
        events.append((kind.removeprefix("event: "), json.loads(payload.removeprefix("data: "))))
    assert events[0][0] == "session"
    assert events[-1][0] == "done", events[-1]
    sid = events[0][1]["conversation_id"]
    detail = client.get(f"{API}/sessions/{sid}").json()
    message = detail["messages"][-1]
    assert message["id"] == events[-1][1]["message_id"]
    assert message["role"] == "assistant" and message["content"]
    assert message["content"] == "".join(d["content"] for k, d in events if k == "token").strip()
    if tool:
        calls = [d["call_id"] for k, d in events if k == "tool_start"]
        ends = [d["call_id"] for k, d in events if k == "tool_end"]
        assert calls and sorted(calls) == sorted(ends)
        assert any(t["tool_name"] == tool and t["status"] == "success" for t in message["tool_traces"])
    else:
        assert message["tool_traces"] == []
    return sid, message


def test_chat_history(client):
    sid, msg = chat(client, "请记住本次测试代号是蓝鲸639，回复收到。")
    _, answer = chat(client, "刚才的测试代号是什么？只回答代号。", sid=sid)
    assert "639" in answer["content"]
    assert client.delete(f"{API}/sessions/{sid}").is_success


def test_kb(client):
    url = API + "/knowledge-bases"
    name = "验收资料"
    kb = client.post(url, json={"name": name}).json()
    path = f"{url}/{kb['id']}"
    assert client.patch(path, json={"description": "白杉展览信息"}).is_success
    docs = path + "/documents"
    note = ("展览.txt", "白杉展览的入场口令为松塔782。".encode())
    result = client.post(docs, files=[("files", note), ("files", ("其它.md", "梨树每周浇水。".encode()))]).json()
    assert len(result["succeeded"]) == 2, result["failed"]
    assert client.post(docs, files={"files": note}).json()["failed"]
    hits = client.post(url + "/search", json={"query": "白杉展览的入场口令", "top_k": 1}).json()
    assert hits[0]["filename"] == note[0]
    _, msg = chat(client, "请调用知识库检索验收资料，白杉展览的入场口令是什么？", "search_knowledge_base")
    assert "782" in msg["content"] and msg["sources"][0]["kb_name"] == name
    assert client.delete(docs + "/" + hits[0]["doc_id"]).is_success
    assert len(client.get(docs).json()) == 1
    assert client.delete(path).is_success
    assert client.get(docs).status_code == 404


@pytest.mark.parametrize("tool,query,expected", [
    ("get_current_time", "请调用时间工具，今天星期几？", "星期"),
    ("get_weather", "请调用天气工具查北京天气并简要回答。", "°C"),
    ("web_search", "调用 web_search 搜索 Python 官方中文文档，给出一个链接。", "http"),
])
def test_external_tools(client, tool, query, expected):
    _, msg = chat(client, query, tool)
    assert any(expected in t["output_preview"] for t in msg["tool_traces"])
    if tool == "web_search":
        assert msg["sources"][0]["url"].startswith("http")


def test_attachment(client):
    sid = client.post(API + "/sessions", json={}).json()["id"]
    path = f"{API}/sessions/{sid}/attachments"
    data = "样例" * 3500 + "本次会议编号为 59186。"
    files = client.post(path, files={"files": ("会议.txt", data.encode())}).json()
    _, msg = chat(client, "调用 read_session_file 从第 7000 字符开始读会议.txt，告诉我会议编号。", "read_session_file", sid)
    assert "59186" in msg["content"]
    assert msg["sources"][0]["source_type"] == "file"
    assert client.delete(path + "/" + files[0]["id"]).is_success


def test_chart(client, monkeypatch):
    # Run only this predefined program, never arbitrary generated code in CI.
    import ast
    code = "import pandas as pd\nimport matplotlib.pyplot as plt\ndf = pd.read_csv('data.csv')\nprint(df['amount'].sum())\nplt.plot(df['amount'])\nplt.show()"
    validate = code_interpreter.validate_python_safety

    def only_sample(program):
        failure = validate(program)
        if failure:
            return failure
        if ast.dump(ast.parse(program)) != ast.dump(ast.parse(code)):
            return "仅允许执行原文代码，请保持代码一致。"
        return None

    monkeypatch.setattr(code_interpreter, "validate_python_safety", only_sample)
    sid = client.post(API + "/sessions", json={}).json()["id"]
    assert client.post(f"{API}/sessions/{sid}/attachments", files={"files": ("data.csv", b"amount\n10\n37\n")}).is_success
    _, msg = chat(client, "只调用一次 code_interpreter 原样执行以下代码，回答求和结果。\n" + code, "code_interpreter", sid)
    assert "47" in msg["content"]
    url = msg["artifacts"][0]["url"]
    assert client.get(url).content.startswith(b"\x89PNG")
    assert client.delete(f"{API}/sessions/{sid}").is_success
    assert client.get(url).status_code == 404
