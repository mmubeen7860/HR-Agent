"""Environment configuration shared by local runs and Render."""
import os
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
MODEL_NAME = os.getenv("MODEL_NAME", "llama-3.3-70b-versatile")
APP_API_TOKEN = os.getenv("APP_API_TOKEN", "")
BACKEND_BASE_URL = os.getenv("BACKEND_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
_workspace = Path(os.getenv("WORKSPACE_DIR", "workspace"))
WORKSPACE_DIR = (_workspace if _workspace.is_absolute() else PROJECT_ROOT / _workspace).resolve()
EMAIL_ENABLED = os.getenv("EMAIL_ENABLED", "false").lower() == "true"
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "")
SMTP_SECURITY = os.getenv("SMTP_SECURITY", "starttls")
