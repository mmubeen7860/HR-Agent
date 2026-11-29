import json
from uuid import uuid4
from fastapi.testclient import TestClient
import sse_backend


AUTH = {"Authorization": "Bearer test-token"}


def test_auth_and_health():
    with TestClient(sse_backend.app) as client:
        assert client.get("/").status_code == 200
        assert client.head("/").status_code == 200
        assert client.get("/health").status_code == 401
        assert client.get("/health", headers=AUTH).json()["groq_configured"] is False


def test_upload_duplicate_validation_and_session_isolation():
    sid = str(uuid4())
    with TestClient(sse_backend.app) as client:
        url = f"/sessions/{sid}/upload"
        assert client.post(url, headers=AUTH, files={"file": ("test.csv", b"x\n1\n")}).status_code == 200
        assert client.post(url, headers=AUTH, files={"file": ("test.csv", b"x\n2\n")}).status_code == 409
        assert client.post(url, headers=AUTH, files={"file": (".env", b"secret")}).status_code == 400
        assert client.post(url, headers=AUTH, files={"file": ("bad.pdf", b"invalid pdf")}).status_code == 400
        assert client.get(f"/sessions/{uuid4()}/files", headers=AUTH).json()["uploads"] == []
        assert client.get(f"/sessions/{sid}/files", headers=AUTH).json()["uploads"] == ["test.csv"]


def test_sse_events_and_no_prompt_role_injection(monkeypatch):
    def fake_agent(*args):
        yield {"event": "token", "content": "Hello"}
        yield {"event": "done"}
    monkeypatch.setattr(sse_backend, "run_agent", fake_agent)
    with TestClient(sse_backend.app) as client:
        body = {"session_id": str(uuid4()), "messages": [{"role": "user", "content": "Hi"}]}
        response = client.post("/stream", headers=AUTH, json=body)
        assert response.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert events == [{"event": "token", "content": "Hello"}, {"event": "done"}]
        assert not sse_backend.active_sessions
        body["messages"][0]["role"] = "system"
        assert client.post("/stream", headers=AUTH, json=body).status_code == 422


def test_samples_report_download_and_confirmation_required():
    import tools
    sid = str(uuid4())
    with TestClient(sse_backend.app) as client:
        assert client.post(f"/sessions/{sid}/samples", headers=AUTH).status_code == 200
        assert len(client.get(f"/sessions/{sid}/files", headers=AUTH).json()["uploads"]) == 2
        report = tools.execute("write_report", {"title": "HR", "content": "10 employees"}, sid, False)
        path = f"/sessions/{sid}/reports/{report['filename']}"
        assert "10 employees" in client.get(path, headers=AUTH).text
        assert client.get(path.replace(sid, str(uuid4())), headers=AUTH).status_code == 404
        draft = tools.execute("draft_email", {"to": "hr@example.com", "subject": "Hi", "body": "Hello"}, sid, False)
        url = f"/sessions/{sid}/drafts/{draft['draft_id']}/send"
        assert client.post(url, headers=AUTH, json={"confirmed": False}).status_code == 422
        assert client.post(url, headers=AUTH, json={"confirmed": True}).status_code == 400
