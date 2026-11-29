"""Run from repo root: uvicorn sse_backend:app --app-dir src --port 8000"""
import json
import secrets
import shutil
import threading
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
import config
import tools
from agent import run_agent, safe_error

app = FastAPI(title="HR Agent — FastAPI SSE Backend", version="1.0.0")
# Demo runs one Uvicorn process. Shared lock serializes email sends/uploads.
# Active streams are guarded per session; no unbounded per-session lock map.
mutation_lock = threading.Lock()
active_sessions = set()


def authenticate(authorization: str = Header(default="")):
    if not config.APP_API_TOKEN:
        raise HTTPException(503, "Set APP_API_TOKEN on the backend and frontend.")
    expected = f"Bearer {config.APP_API_TOKEN}"
    if not secrets.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "Invalid application token.")


def root_for(session_id: UUID):
    return tools.session_dir(str(session_id))


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=16000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: UUID
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    rag_enabled: bool = False

    @model_validator(mode="after")
    def valid_history(self):
        if self.messages[-1].role != "user":
            raise ValueError("The final message must be from the user.")
        if sum(len(m.content) for m in self.messages) > 40000:
            raise ValueError("Conversation is too long. Start a new chat.")
        return self


@app.get("/")
@app.head("/")
def home():
    return {"message": "HR agent backend is running.", "version": "1.0.0"}


@app.get("/health", dependencies=[Depends(authenticate)])
def health():
    return {"status": "ok", "groq_configured": bool(config.GROQ_API_KEY),
            "search_configured": bool(config.TAVILY_API_KEY),
            "email_enabled": config.EMAIL_ENABLED and bool(config.SMTP_HOST and config.SMTP_FROM),
            "model": config.MODEL_NAME}


@app.post("/stream", dependencies=[Depends(authenticate)])
def stream_response(request: ChatRequest):
    sid = str(request.session_id)
    with mutation_lock:
        if sid in active_sessions:
            raise HTTPException(409, "A request is already running for this session.")
        active_sessions.add(sid)

    def generate():
        try:
            yield ': connected\n\n'
            for event in run_agent([m.model_dump() for m in request.messages], sid, request.rag_enabled):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            with mutation_lock:
                active_sessions.discard(sid)
    return StreamingResponse(generate(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/sessions/{session_id}/files", dependencies=[Depends(authenticate)])
def list_files(session_id: UUID):
    root = root_for(session_id)
    return {"uploads": sorted(p.name for p in (root / "uploads").iterdir() if p.is_file()),
            "reports": sorted(p.name for p in (root / "reports").iterdir() if p.is_file()),
            "drafts": [tools.load_draft(root, p.stem) for p in sorted((root / "drafts").glob("*.json"))]}


@app.post("/sessions/{session_id}/upload", dependencies=[Depends(authenticate)])
def upload(session_id: UUID, file: UploadFile = File(...)):
    root = root_for(session_id)
    try:
        path = tools.safe_file(root / "uploads", file.filename or "")
        if path.suffix.lower() not in {".csv", ".txt", ".md", ".pdf"}:
            raise ValueError("Upload CSV, TXT, MD or text-based PDF files only.")
        content = file.file.read(tools.MAX_FILE_BYTES + 1)
        if len(content) > tools.MAX_FILE_BYTES:
            raise ValueError("File exceeds the 5 MiB limit.")
        with mutation_lock:
            if str(session_id) in active_sessions:
                raise HTTPException(409, "Wait for the current chat request before uploading.")
            if path.exists():
                raise HTTPException(409, "Filename already exists. Rename it before uploading.")
            existing = list((root / "uploads").iterdir())
            if len(existing) >= 20 or sum(p.stat().st_size for p in existing) + len(content) > 20 * 1024 * 1024:
                raise ValueError("Session upload limit: 20 files or 20 MiB.")
            path.write_bytes(content)
            try:
                text = tools.extract_text(path)
                if not text.strip():
                    raise ValueError("No text found. Scanned PDFs require OCR, which this demo does not include.")
            except Exception:
                path.unlink(missing_ok=True)
                raise ValueError("Cannot read file. Use UTF-8 text/CSV or a text-based PDF of up to 100 pages.") from None
        return {"filename": path.name, "status": "uploaded"}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/sessions/{session_id}/samples", dependencies=[Depends(authenticate)])
def samples(session_id: UUID):
    root = root_for(session_id)
    with mutation_lock:
        if str(session_id) in active_sessions:
            raise HTTPException(409, "Wait for the current chat request.")
        for name in ("employees.csv", "hr_policy.md"):
            destination = root / "uploads" / name
            if not destination.exists():
                shutil.copyfile(config.PROJECT_ROOT / "samples" / name, destination)
    return {"status": "loaded", "note": "Fictional training data only."}


@app.get("/sessions/{session_id}/reports/{filename}", dependencies=[Depends(authenticate)])
def report(session_id: UUID, filename: str):
    try:
        path = tools.safe_file(root_for(session_id) / "reports", filename)
        if not path.is_file():
            raise HTTPException(404, "Report not found.")
        return FileResponse(path, filename=path.name, media_type="text/markdown")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


class ConfirmSend(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: Literal[True]


@app.post("/sessions/{session_id}/drafts/{draft_id}/send", dependencies=[Depends(authenticate)])
def send(session_id: UUID, draft_id: str, confirmation: ConfirmSend):
    with mutation_lock:
        try:
            return tools.send_draft(root_for(session_id), draft_id)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(400, safe_error(exc)) from None
        except Exception:
            raise HTTPException(502, "SMTP send failed. Delivery may be unknown; inspect your mailbox and draft status before creating another draft.") from None
