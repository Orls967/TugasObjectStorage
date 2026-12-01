import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(
            f"Konfigurasi '{name}' belum diatur. Pastikan file .env sudah dibuat dari .env.example."
        )
    return value


MINIO_ROOT_USER = _require_env("MINIO_ROOT_USER")
MINIO_ROOT_PASSWORD = _require_env("MINIO_ROOT_PASSWORD")
MINIO_ENDPOINT = _require_env("MINIO_ENDPOINT")
MINIO_BUCKET = _require_env("MINIO_BUCKET")
MINIO_REGION = "us-east-1"

FLASK_SECRET_KEY = _require_env("FLASK_SECRET_KEY")
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "15"))
MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024

DATABASE_PATH = BASE_DIR / "gallery.db"

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "heic", "heif"}
CATEGORIES = ["Alam", "Kampus", "Makanan", "Orang", "Dokumen", "Lainnya"]
