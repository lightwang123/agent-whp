import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = Path(os.environ.get("LGCHAT_DATA_DIR", str(ROOT / "data")))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "chat.db"
CHECKPOINT_DB = DATA_DIR / "checkpoints.db"

DEFAULT_BASE_URL = "https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1"
KEY_ENV = "QWENCLOUD_TOKEN_PLAN_API_KEY"

# 优先展示的对话模型；其余接口返回的模型按字母序附后
PREFERRED_MODELS = [
    "deepseek-v4.1-flash",
    "deepseek-v4-pro-0813",
    "qwen3.8-max",
    "qwen4-max",
    "deepseek-v4-pro",
    "deepseek-v4.1-flash-1214",
    "deepseek-v4.1-flash-1017",
    "deepseek-v4-flash-0731",
    "qwen3.8-flash",
    "qwen3.7-plus",
    "qwen3.7-max",
    "qwen3.6-flash",
    "glm-5.3",
    "glm-5.4",
    "glm-5.2",
]

NON_CHAT_KEYWORDS = (
    "wan", "image", "audio", "tts", "asr", "realtime", "video",
    "happywan", "decision-model", "embed", "rerank", "auto",
)


def _key_from_qwen_settings() -> str:
    settings = Path.home() / ".qwen" / "settings.json"
    try:
        data = json.loads(settings.read_text(encoding="utf-8"))
    except Exception:
        return ""
    env = data.get("env")
    if isinstance(env, dict) and isinstance(env.get(KEY_ENV), str):
        return env[KEY_ENV]
    return ""


def api_key() -> str:
    return (
        os.environ.get("LGCHAT_API_KEY")
        or os.environ.get(KEY_ENV)
        or os.environ.get("WHP_API_KEY")
        or _key_from_qwen_settings()
    )


def base_url() -> str:
    return (os.environ.get("LGCHAT_API_BASE") or DEFAULT_BASE_URL).rstrip("/")


def default_model() -> str:
    return os.environ.get("LGCHAT_MODEL") or "deepseek-v4.1-flash"


def cors_origins() -> list[str]:
    raw = os.environ.get("LGCHAT_CORS_ORIGINS", "").strip()
    if not raw:
        return ["*"]
    return [o.strip() for o in raw.split(",") if o.strip()] or ["*"]


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
