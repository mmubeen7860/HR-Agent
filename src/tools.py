"""Small, validated tools. No eval, exec, shell, or unrestricted Python REPL."""
import ast
import hashlib
import json
import math
import operator
import re
import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import pandas as pd
import requests
from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
import config

MAX_FILE_BYTES = 5 * 1024 * 1024


def session_dir(session_id: str) -> Path:
    sid = str(UUID(session_id))
    root = config.WORKSPACE_DIR / sid
    for folder in ("uploads", "reports", "drafts"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    return root


def safe_file(root: Path, filename: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", filename):
        raise ValueError("Use a filename with letters, numbers, dots, underscores or hyphens, up to 100 characters.")
    result = (root / filename).resolve()
    if result.parent != root.resolve() or result.is_symlink():
        raise ValueError("Invalid file path.")
    return result


def extract_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        reader = PdfReader(path)
        if len(reader.pages) > 100:
            raise ValueError("PDF limit is 100 pages.")
        return "\n".join((p.extract_text() or "") for p in reader.pages)[:100_000]
    return path.read_text(encoding="utf-8-sig")[:100_000]


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Empty(Args):
    pass


class ReadFile(Args):
    filename: str


class Search(Args):
    query: str = Field(min_length=2, max_length=500)


class Calculate(Args):
    expression: str = Field(min_length=1, max_length=200)


class AnalyseCSV(Args):
    filename: str
    operation: Literal["summary", "count", "sum", "mean", "min", "max"] = "summary"
    column: str | None = None
    group_by: str | None = None


class WriteReport(Args):
    title: str = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=30_000)


class DraftEmail(Args):
    to: str = Field(max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=30_000)
    attachment: str | None = None


def schema(name, description, model):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": model.model_json_schema(),
    }}


MODELS = {
    "list_files": Empty, "read_file": ReadFile, "web_search": Search,
    "calculate": Calculate, "analyse_csv": AnalyseCSV,
    "write_report": WriteReport, "draft_email": DraftEmail,
    "search_documents": Search,
}
DESCRIPTIONS = {
    "list_files": "List uploaded files and created reports in this session. Use to discover exact filenames.",
    "read_file": "Read an uploaded CSV, TXT or MD file (first 16000 characters). PDF policies require search_documents and RAG enabled.",
    "web_search": "Search the public web using Tavily. Returns source titles, URLs and extracts; cite URLs. Never put private employee data into search queries.",
    "calculate": "Evaluate arithmetic using Python: +, -, *, /, //, % and parentheses only. No arbitrary code.",
    "analyse_csv": "Analyse an uploaded CSV using predefined pandas operations. summary gives rows, columns, missing values and numeric statistics. count counts rows, optionally grouped. sum/mean/min/max need column; group_by is optional. Results capped at 50 groups.",
    "write_report": "Create a downloadable Markdown report from a title and content. Returns its exact filename. Never overwrites files.",
    "draft_email": "Create an email DRAFT for a single recipient, optionally attaching a report by exact filename. Does not send. User must review and click Send in UI.",
    "search_documents": "Retrieve relevant passages from uploaded TXT/MD/PDF policies using lexical keyword search. Cite filename and chunk number. Requires RAG enabled. Not semantic/vector search.",
}


def definitions(rag_enabled: bool):
    return [schema(name, DESCRIPTIONS[name], model) for name, model in MODELS.items()
            if name != "search_documents" or rag_enabled]


def calculate(expression: str):
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
    tree = ast.parse(expression, mode="eval")
    if len(list(ast.walk(tree))) > 60:
        raise ValueError("Expression is too complex.")

    def walk(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = node.value
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = walk(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        elif isinstance(node, ast.BinOp) and type(node.op) in ops:
            value = ops[type(node.op)](walk(node.left), walk(node.right))
        else:
            raise ValueError("Only arithmetic is supported; Python execution is disabled.")
        if abs(value) > 1e15 or not math.isfinite(value):
            raise ValueError("Result exceeds the allowed range.")
        return value

    return {"expression": expression, "result": walk(tree.body)}


def csv_analysis(path: Path, args: AnalyseCSV):
    if path.suffix.lower() != ".csv":
        raise ValueError("Select an uploaded CSV file.")
    df = pd.read_csv(path, nrows=50_001)
    if len(df) > 50_000 or len(df.columns) > 100:
        raise ValueError("CSV limit: 50000 rows and 100 columns.")
    if args.operation == "summary":
        numeric = df.select_dtypes(include="number")
        return {"rows": len(df), "columns": list(df.columns),
                "missing": df.isna().sum().to_dict(),
                "numeric_summary": json.loads(numeric.describe().to_json()) if len(numeric.columns) else {}}
    if args.group_by and args.group_by not in df:
        raise ValueError(f"Unknown group column: {args.group_by}")
    if args.operation == "count":
        if not args.group_by:
            return {"rows": len(df)}
        series = df.groupby(args.group_by, dropna=False).size().rename("count")
    else:
        if not args.column or args.column not in df:
            raise ValueError("A valid numeric column is required.")
        if not pd.api.types.is_numeric_dtype(df[args.column]):
            raise ValueError("The selected column is not numeric.")
        if not args.group_by:
            val = getattr(df[args.column], args.operation)()
            return {"column": args.column, "operation": args.operation,
                    "result": None if pd.isna(val) else float(val)}
        series = getattr(df.groupby(args.group_by, dropna=False)[args.column], args.operation)()
        # Avoid duplicate column names when grouping by the selected numeric column.
        series = series.rename("result")
    return {"operation": args.operation, "total_groups": len(series), "truncated": len(series) > 50,
            "results": json.loads(series.head(50).reset_index().to_json(orient="records"))}


def search_documents(root: Path, query: str):
    stop = {"the", "a", "an", "is", "are", "what", "how", "our", "of", "to", "and", "in", "for", "do", "we"}
    tokens = set(re.findall(r"[a-z0-9]+", query.lower())) - stop
    if not tokens:
        return {"matches": [], "note": "Use more specific policy keywords."}
    matches = []
    for path in sorted((root / "uploads").iterdir()):
        if path.suffix.lower() not in {".txt", ".md", ".pdf"}:
            continue
        text = extract_text(path)
        for i, offset in enumerate(range(0, len(text), 800), start=1):
            chunk = text[offset:offset + 1000]
            words = set(re.findall(r"[a-z0-9]+", chunk.lower()))
            score = len(tokens & words) / len(tokens)
            if score:
                matches.append({"source": path.name, "chunk": i, "score": round(score, 3), "text": chunk})
    matches.sort(key=lambda item: item["score"], reverse=True)
    return {"method": "lexical keyword overlap", "matches": matches[:4],
            "note": "No matches means no grounded answer; ask for a document or a more specific query."}


def draft_email(root: Path, args: DraftEmail):
    if not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", args.to):
        raise ValueError("Provide exactly one valid recipient email address.")
    if "\r" in args.subject or "\n" in args.subject:
        raise ValueError("Subject must be a single line.")
    attachment_hash = None
    if args.attachment:
        path = safe_file(root / "reports", args.attachment)
        attachment_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    draft_id = uuid4().hex
    draft = {"id": draft_id, "to": args.to, "subject": args.subject,
             "body": args.body, "attachment": args.attachment,
             "attachment_sha256": attachment_hash, "status": "draft"}
    (root / "drafts" / f"{draft_id}.json").write_text(json.dumps(draft), encoding="utf-8")
    return {"draft_id": draft_id, "status": "awaiting_user_confirmation", "to": args.to,
            "subject": args.subject, "attachment": args.attachment}


def load_draft(root: Path, draft_id: str):
    if not re.fullmatch(r"[a-f0-9]{32}", draft_id):
        raise ValueError("Invalid draft ID.")
    return json.loads((root / "drafts" / f"{draft_id}.json").read_text(encoding="utf-8"))


def send_draft(root: Path, draft_id: str):
    """Called only by the UI confirmation endpoint, never exposed as an LLM tool."""
    if not config.EMAIL_ENABLED or not config.SMTP_HOST or not config.SMTP_FROM:
        raise ValueError("Email sending is disabled. Configure EMAIL_ENABLED and SMTP settings on the backend.")
    if config.SMTP_SECURITY not in {"starttls", "ssl"}:
        raise ValueError("SMTP_SECURITY must be starttls or ssl.")
    draft = load_draft(root, draft_id)
    if draft["status"] != "draft":
        raise ValueError(f"Draft status is {draft['status']}; it cannot be sent again.")
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = config.SMTP_FROM, draft["to"], draft["subject"]
    message.set_content(draft["body"])
    if draft["attachment"]:
        path = safe_file(root / "reports", draft["attachment"])
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != draft["attachment_sha256"]:
            raise ValueError("Attachment changed. Create and review a new draft.")
        message.add_attachment(content, maintype="text", subtype="markdown", filename=path.name)
    path = root / "drafts" / f"{draft_id}.json"
    # Mark before network IO. An interrupted send must never be retried automatically.
    draft["status"] = "sending_or_delivery_unknown"
    path.write_text(json.dumps(draft), encoding="utf-8")
    smtp_class = smtplib.SMTP_SSL if config.SMTP_SECURITY == "ssl" else smtplib.SMTP
    kwargs = {"timeout": 30}
    if config.SMTP_SECURITY == "ssl":
        kwargs["context"] = ssl.create_default_context()
    with smtp_class(config.SMTP_HOST, config.SMTP_PORT, **kwargs) as smtp:
        if config.SMTP_SECURITY == "starttls":
            smtp.starttls(context=ssl.create_default_context())
        if config.SMTP_USER:
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
        smtp.send_message(message)
    draft["status"] = "sent"
    path.write_text(json.dumps(draft), encoding="utf-8")
    return {"status": "sent", "draft_id": draft_id}


def execute(name: str, arguments: dict, session_id: str, rag_enabled: bool):
    if name not in MODELS:
        raise ValueError("Unknown tool.")
    args = MODELS[name].model_validate(arguments)
    root = session_dir(session_id)
    if name == "list_files":
        return {folder: sorted(p.name for p in (root / folder).iterdir() if p.is_file())
                for folder in ("uploads", "reports")}
    if name == "read_file":
        path = safe_file(root / "uploads", args.filename)
        if path.suffix.lower() in {".txt", ".md", ".pdf"} and not rag_enabled:
            raise ValueError("Policy document access is disabled. Enable RAG in the sidebar.")
        if path.suffix.lower() not in {".csv", ".txt", ".md"}:
            raise ValueError("For PDFs, use search_documents.")
        text = extract_text(path)
        return {"filename": path.name, "text": text[:16000], "truncated": len(text) > 16000}
    if name == "calculate":
        return calculate(args.expression)
    if name == "analyse_csv":
        return csv_analysis(safe_file(root / "uploads", args.filename), args)
    if name == "write_report":
        filename = f"report_{datetime.now(timezone.utc):%Y%m%d_%H%M%S}_{uuid4().hex[:8]}.md"
        content = f"# {args.title}\n\n{args.content}\n"
        (root / "reports" / filename).write_text(content, encoding="utf-8")
        return {"filename": filename, "characters": len(content), "status": "created"}
    if name == "draft_email":
        return draft_email(root, args)
    if name == "search_documents":
        if not rag_enabled:
            raise ValueError("RAG is disabled.")
        return search_documents(root, args.query)
    if name == "web_search":
        if not config.TAVILY_API_KEY:
            raise ValueError("Web search is unavailable: configure TAVILY_API_KEY on the backend.")
        response = requests.post("https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {config.TAVILY_API_KEY}"},
            json={"query": args.query, "search_depth": "basic", "max_results": 4}, timeout=30)
        if not response.ok:
            raise ValueError(f"Web search provider returned HTTP {response.status_code}.")
        return {"results": [{"title": r.get("title"), "url": r.get("url"),
                             "content": r.get("content", "")[:1800]}
                            for r in response.json().get("results", [])[:4]]}
    raise ValueError("Tool is not implemented.")
