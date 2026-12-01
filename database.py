import sqlite3
from datetime import datetime
from typing import Optional

import config


def _get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Buat tabel photos dan indeks pencarian jika belum ada."""
    with _get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS photos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                object_key TEXT UNIQUE NOT NULL,
                bucket TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                tags TEXT,
                category TEXT NOT NULL,
                content_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                taken_at TEXT,
                camera TEXT,
                uploaded_at TEXT NOT NULL,
                updated_at TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_photos_uploaded_at ON photos(uploaded_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_photos_category ON photos(category)"
        )
        conn.commit()


def insert_photo(data: dict) -> int:
    """Simpan baris metadata foto baru ke SQLite dan kembalikan ID-nya."""
    with _get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO photos (
                object_key, bucket, original_filename, title, description,
                tags, category, content_type, size_bytes, width, height,
                taken_at, camera, uploaded_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["object_key"],
                data["bucket"],
                data["original_filename"],
                data["title"],
                data.get("description"),
                data.get("tags"),
                data["category"],
                data["content_type"],
                data["size_bytes"],
                data["width"],
                data["height"],
                data.get("taken_at"),
                data.get("camera"),
                data["uploaded_at"],
                data.get("updated_at"),
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)


def update_photo(
    photo_id: int,
    title: str,
    description: Optional[str],
    tags: Optional[str],
    category: str,
    updated_at: Optional[str] = None,
) -> bool:
    """Perbarui metadata foto di SQLite beserta waktu perubahan (updated_at)."""
    ts = updated_at or datetime.now().isoformat(timespec="seconds")
    with _get_connection() as conn:
        cursor = conn.execute(
            """
            UPDATE photos
            SET title = ?,
                description = ?,
                tags = ?,
                category = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (title, description, tags, category, ts, photo_id),
        )
        conn.commit()
        return cursor.rowcount > 0


def search_photos(
    keyword: Optional[str] = None,
    category: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
) -> list[dict]:
    """Cari foto dengan filter kata kunci, kategori, dan rentang tanggal upload."""
    conditions: list[str] = []
    params: list[str] = []

    if keyword and keyword.strip():
        kw = f"%{keyword.strip().lower()}%"
        conditions.append(
            """(
                LOWER(title) LIKE ?
                OR LOWER(COALESCE(description, '')) LIKE ?
                OR LOWER(COALESCE(tags, '')) LIKE ?
                OR LOWER(original_filename) LIKE ?
            )"""
        )
        params.extend([kw, kw, kw, kw])

    if category and category.strip() and category.strip() != "Semua":
        conditions.append("category = ?")
        params.append(category.strip())

    if date_from and date_from.strip():
        conditions.append("substr(uploaded_at, 1, 10) >= ?")
        params.append(date_from.strip())

    if date_to and date_to.strip():
        conditions.append("substr(uploaded_at, 1, 10) <= ?")
        params.append(date_to.strip())

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    query = f"""
        SELECT *
        FROM photos
        {where_clause}
        ORDER BY uploaded_at DESC, id DESC
    """

    with _get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]


def get_photo(photo_id: int) -> Optional[dict]:
    """Ambil satu baris foto berdasarkan ID."""
    with _get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM photos WHERE id = ?", (photo_id,)
        ).fetchone()
        return dict(row) if row else None


def delete_photo(photo_id: int) -> bool:
    """Hapus baris foto berdasarkan ID."""
    with _get_connection() as conn:
        cursor = conn.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
        conn.commit()
        return cursor.rowcount > 0


def count_photos() -> int:
    """Hitung seluruh foto yang tercatat di database."""
    with _get_connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS total FROM photos").fetchone()
        return int(row["total"]) if row else 0
