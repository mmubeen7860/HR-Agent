import json
from uuid import uuid4
from unittest.mock import MagicMock
import pytest
import config
import tools


def workspace():
    sid = str(uuid4())
    return sid, tools.session_dir(sid)


def test_csv_grouping_and_missing_values():
    sid, root = workspace()
    (root / "uploads" / "test.csv").write_text("team,salary\nA,100\nA,200\nB,300\nB,\n")
    result = tools.execute("analyse_csv", {"filename": "test.csv", "operation": "mean",
                          "column": "salary", "group_by": "team"}, sid, False)
    assert result["results"] == [{"team": "A", "result": 150}, {"team": "B", "result": 300}]
    summary = tools.execute("analyse_csv", {"filename": "test.csv"}, sid, False)
    assert summary["rows"] == 4
    assert summary["missing"]["salary"] == 1


def test_csv_group_count_counts_rows_not_non_null_cells():
    sid, root = workspace()
    (root / "uploads" / "t.csv").write_text("team,v\nA,\nA,1\nB,2\n")
    result = tools.execute("analyse_csv", {"filename": "t.csv", "operation": "count", "group_by": "team"}, sid, False)
    assert result["results"] == [{"team": "A", "count": 2}, {"team": "B", "count": 1}]


@pytest.mark.parametrize("name", ["../.env", "/etc/passwd", "a/b.csv", "..", "a\\b.csv"])
def test_path_traversal_rejected(name):
    _, root = workspace()
    with pytest.raises(ValueError):
        tools.safe_file(root / "uploads", name)


def test_session_isolation():
    first, root = workspace()
    second, _ = workspace()
    (root / "uploads" / "private.csv").write_text("x\n1\n")
    with pytest.raises(FileNotFoundError):
        tools.execute("read_file", {"filename": "private.csv"}, second, False)


def test_rag_disabled_blocks_both_retrieval_and_document_reads():
    sid, root = workspace()
    (root / "uploads" / "policy.md").write_text("Annual leave is 24 days.")
    for name, args in [("search_documents", {"query": "annual leave"}), ("read_file", {"filename": "policy.md"})]:
        with pytest.raises(ValueError, match="disabled"):
            tools.execute(name, args, sid, False)
    assert "search_documents" not in [s["function"]["name"] for s in tools.definitions(False)]
    result = tools.execute("search_documents", {"query": "annual leave"}, sid, True)
    assert result["matches"][0]["source"] == "policy.md"
    assert result["matches"][0]["chunk"] == 1


@pytest.mark.parametrize("expression", ["__import__('os').getcwd()", "2**1000000", "[1]*100000", "True+1", "1/0"])
def test_calculator_rejects_code_and_unbounded_operations(expression):
    with pytest.raises((ValueError, ZeroDivisionError)):
        tools.calculate(expression)


def test_calculation_and_reports():
    assert tools.calculate("(120 + 80) / 4")["result"] == 50
    sid, root = workspace()
    args = {"title": "Summary", "content": "There are 10 employees."}
    first = tools.execute("write_report", args, sid, False)
    second = tools.execute("write_report", args, sid, False)
    assert first["filename"] != second["filename"]
    assert (root / "reports" / first["filename"]).read_text().startswith("# Summary")


def test_draft_requires_separate_send_and_rejects_header_injection():
    sid, root = workspace()
    result = tools.execute("draft_email", {"to": "hr@example.com", "subject": "Report", "body": "Hello"}, sid, False)
    assert tools.load_draft(root, result["draft_id"])["status"] == "draft"
    assert "send_email" not in tools.MODELS
    with pytest.raises(ValueError, match="disabled"):
        tools.send_draft(root, result["draft_id"])
    with pytest.raises(ValueError):
        tools.draft_email(root, tools.DraftEmail(to="hr@example.com", subject="Hi\nBcc: evil@example.com", body="Hi"))


def configure_smtp(monkeypatch):
    monkeypatch.setattr(config, "EMAIL_ENABLED", True)
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(config, "SMTP_FROM", "sender@example.com")
    monkeypatch.setattr(config, "SMTP_USER", "")
    factory = MagicMock()
    monkeypatch.setattr(tools.smtplib, "SMTP", factory)
    return factory.return_value.__enter__.return_value


def test_email_confirmation_sends_reviewed_attachment_once(monkeypatch):
    smtp = configure_smtp(monkeypatch)
    sid, root = workspace()
    report = tools.execute("write_report", {"title": "Summary", "content": "10 employees"}, sid, False)
    draft = tools.draft_email(root, tools.DraftEmail(to="hr@example.com", subject="Report", body="Attached", attachment=report["filename"]))
    assert tools.send_draft(root, draft["draft_id"])["status"] == "sent"
    message = smtp.send_message.call_args.args[0]
    assert message["To"] == "hr@example.com"
    assert next(message.iter_attachments()).get_filename() == report["filename"]
    with pytest.raises(ValueError, match="cannot be sent again"):
        tools.send_draft(root, draft["draft_id"])


def test_ambiguous_email_failure_is_not_retried(monkeypatch):
    smtp = configure_smtp(monkeypatch)
    smtp.send_message.side_effect = OSError("connection dropped")
    _, root = workspace()
    draft = tools.draft_email(root, tools.DraftEmail(to="hr@example.com", subject="Hi", body="Hello"))
    with pytest.raises(OSError):
        tools.send_draft(root, draft["draft_id"])
    assert tools.load_draft(root, draft["draft_id"])["status"] == "sending_or_delivery_unknown"
    with pytest.raises(ValueError):
        tools.send_draft(root, draft["draft_id"])
    assert smtp.send_message.call_count == 1


def test_search_request_and_sources(monkeypatch):
    monkeypatch.setattr(config, "TAVILY_API_KEY", "test-key")
    response = MagicMock(ok=True)
    response.json.return_value = {"results": [{"title": "Source", "url": "https://example.com", "content": "Extract"}]}
    post = MagicMock(return_value=response)
    monkeypatch.setattr(tools.requests, "post", post)
    sid, _ = workspace()
    result = tools.execute("web_search", {"query": "employee retention"}, sid, False)
    assert result["results"][0]["url"] == "https://example.com"
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer test-key"
