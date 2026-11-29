"""Exercise Streamlit against the real FastAPI routes, with only Groq mocked."""
from pathlib import Path
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest
import sse_backend
import tools


def test_chat_sample_files_report_and_email_draft(monkeypatch):
    def fake_agent(messages, session_id, rag_enabled):
        result = tools.execute("analyse_csv", {"filename": "employees.csv", "operation": "count"}, session_id, rag_enabled)
        report = tools.execute("write_report", {"title": "Headcount", "content": f"Employees: {result['rows']}"}, session_id, rag_enabled)
        draft = tools.execute("draft_email", {"to": "hr@example.com", "subject": "Headcount", "body": "10 employees", "attachment": report["filename"]}, session_id, rag_enabled)
        yield {"event": "tool_start", "name": "analyse_csv"}
        yield {"event": "tool_result", "name": "write_report", "result": report}
        yield {"event": "tool_result", "name": "draft_email", "result": draft}
        yield {"event": "token", "content": "There are 10 employees. Report created and email drafted."}
        yield {"event": "done"}

    monkeypatch.setattr(sse_backend, "run_agent", fake_agent)
    with TestClient(sse_backend.app) as client:
        def adapter(method, url, **kwargs):
            kwargs.pop("timeout", None)
            kwargs.pop("stream", None)
            path = url.split("8000", 1)[1]
            result = client.request(method, path, **kwargs)
            response = requests.Response()
            response.status_code = result.status_code
            response._content = result.content
            response._content_consumed = True
            response.headers.update(dict(result.headers))
            response.encoding = "utf-8"
            return response

        monkeypatch.setattr(requests, "request", adapter)
        app_path = Path(__file__).resolve().parents[1] / "src" / "app.py"
        at = AppTest.from_file(str(app_path)).run(timeout=20)
        assert not at.exception
        load = next(b for b in at.button if b.label == "Load fictional sample files")
        load.click().run(timeout=20)
        assert not at.exception
        at.chat_input[0].set_value("Count employees, create a report and draft an email.").run(timeout=20)
        assert not at.exception
        assert any("10 employees" in m.value for m in at.markdown)
        assert any(b.label.startswith("Prepare report_") for b in at.button)
        assert any(b.label == "Send this email" and b.disabled for b in at.button)
        assert any(c.label.startswith("I reviewed") for c in at.checkbox)
