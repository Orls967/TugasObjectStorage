from datetime import datetime
from io import BytesIO
import sys
import uuid
from typing import Optional

from botocore.exceptions import BotoCoreError, ClientError
from flask import (
    Flask,
    flash,
     jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from werkzeug.exceptions import RequestEntityTooLarge

import config
import database
import storage

# Aktifkan dukungan format HEIC/HEIF pada Pillow (misalnya foto dari iPhone)
register_heif_opener()

app = Flask(__name__)
app.secret_key = config.FLASK_SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = config.MAX_CONTENT_LENGTH

_INDO_MONTHS = {
    1: "Jan",
    2: "Feb",
    3: "Mar",
    4: "Apr",
    5: "Mei",
    6: "Jun",
    7: "Jul",
    8: "Agu",
    9: "Sep",
    10: "Okt",
    11: "Nov",
    12: "Des",
}

_CONTENT_TYPE_MAP = {
    "jpg": ("jpg", "image/jpeg"),
    "jpeg": ("jpg", "image/jpeg"),
    "png": ("png", "image/png"),
    "webp": ("webp", "image/webp"),
    "heic": ("jpg", "image/jpeg"),
    "heif": ("jpg", "image/jpeg"),
}


def normalize_tags(raw_tags: str) -> str:
    """Rapikan daftar tag: pisah koma, huruf kecil, tanpa spasi berlebih, tanpa duplikat."""
    if not raw_tags:
        return ""
    seen: dict[str, None] = {}
    for item in raw_tags.split(","):
        cleaned = " ".join(item.strip().lower().split())
        if cleaned and cleaned not in seen:
            seen[cleaned] = None
    return ",".join(seen.keys())


def split_tags(tags_str: Optional[str]) -> list[str]:
    """Ubah string tag dari database menjadi list untuk ditampilkan di template."""
    if not tags_str:
        return []
    return [t.strip() for t in tags_str.split(",") if t.strip()]


def _clean_exif_str(val) -> str:
    if val is None:
        return ""
    if isinstance(val, bytes):
        val = val.decode("utf-8", errors="ignore")
    return str(val).replace("\x00", "").strip()


def extract_exif_info(img: Image.Image) -> tuple[Optional[str], Optional[str]]:
    """Ambil tanggal pengambilan (DateTimeOriginal) dan info kamera (Make + Model) dari EXIF."""
    taken_at: Optional[str] = None
    camera: Optional[str] = None

    try:
        exif = img.getexif()
        if not exif:
            return None, None

        # DateTimeOriginal (0x9003 / 36867) berada di sub-IFD Exif pada Pillow modern
        raw_dt = ""
        try:
            exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
            raw_dt = _clean_exif_str(exif_ifd.get(36867))
        except Exception:
            raw_dt = ""

        if not raw_dt:
            raw_dt = _clean_exif_str(exif.get(36867))

        if raw_dt:
            try:
                parsed_dt = datetime.strptime(raw_dt, "%Y:%m:%d %H:%M:%S")
                taken_at = parsed_dt.isoformat(timespec="seconds")
            except ValueError:
                taken_at = raw_dt

        make = _clean_exif_str(exif.get(271))
        model = _clean_exif_str(exif.get(272))
        if make and model:
            if model.lower().startswith(make.lower()):
                camera = model
            else:
                camera = f"{make} {model}"
        elif model:
            camera = model
        elif make:
            camera = make
    except Exception:
        return None, None

    return taken_at, camera


def process_uploaded_image(
    raw_bytes: bytes, ext: str
) -> tuple[bytes, str, str, int, int, Optional[str], Optional[str]]:
    """Validasi gambar dengan Pillow, baca EXIF + orientasi, dan konversi HEIC/HEIF ke JPEG."""
    with Image.open(BytesIO(raw_bytes)) as img:
        img.load()
        taken_at, camera = extract_exif_info(img)
        transposed = ImageOps.exif_transpose(img)
        width, height = transposed.size

        stored_ext, content_type = _CONTENT_TYPE_MAP[ext]
        is_heif = ext in {"heic", "heif"} or (img.format or "").upper() in {
            "HEIF",
            "HEIC",
        }

        if is_heif:
            rgb_img = (
                transposed
                if transposed.mode in ("RGB", "L")
                else transposed.convert("RGB")
            )
            out_buffer = BytesIO()
            exif_bytes = b""
            try:
                exif_obj = transposed.getexif()
                if exif_obj:
                    exif_bytes = exif_obj.tobytes()
            except Exception:
                exif_bytes = b""

            save_kwargs = {"format": "JPEG", "quality": 90}
            if exif_bytes:
                save_kwargs["exif"] = exif_bytes
            rgb_img.save(out_buffer, **save_kwargs)
            stored_bytes = out_buffer.getvalue()
        else:
            stored_bytes = raw_bytes

    return stored_bytes, stored_ext, content_type, width, height, taken_at, camera


@app.template_filter("filesize")
def format_filesize(size_bytes: Optional[int]) -> str:
    """Format ukuran byte menjadi B / KB / MB yang mudah dibaca."""
    size = int(size_bytes or 0)
    if size == 0:
        return "0 KB"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


@app.template_filter("indo_datetime")
def format_indo_datetime(value, include_time: bool = True) -> str:
    """Format ISO datetime atau objek datetime menjadi 'DD MMM YYYY, HH:mm' berbahasa Indonesia."""
    if not value:
        return "-"
    dt: Optional[datetime] = None
    if isinstance(value, datetime):
        dt = value.astimezone() if value.tzinfo else value
    elif isinstance(value, str):
        cleaned = value.strip()
        for fmt in (None, "%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                if fmt is None:
                    dt = datetime.fromisoformat(cleaned)
                else:
                    dt = datetime.strptime(cleaned, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            return cleaned

    if dt is None:
        return "-"

    month_name = _INDO_MONTHS.get(dt.month, str(dt.month))
    if include_time:
        return f"{dt.day:02d} {month_name} {dt.year}, {dt.hour:02d}:{dt.minute:02d}"
    return f"{dt.day:02d} {month_name} {dt.year}"


@app.context_processor
def inject_globals():
    return {
        "categories": config.CATEGORIES,
        "max_upload_mb": config.MAX_UPLOAD_MB,
        "bucket_name": config.MINIO_BUCKET,
        "split_tags": split_tags,
    }


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_exc):
    flash(
        f"Ukuran file melebihi batas maksimal {config.MAX_UPLOAD_MB} MB.",
        "error",
    )
    return redirect(url_for("upload"))


@app.errorhandler(404)
def handle_not_found(_exc):
    flash("Halaman atau foto yang Anda cari tidak ditemukan.", "error")
    return redirect(url_for("index"))


@app.errorhandler(405)
def handle_method_not_allowed(_exc):
    flash("Metode permintaan tidak diizinkan.", "error")
    return redirect(url_for("index"))


@app.errorhandler(500)
def handle_internal_error(_exc):
    flash("Terjadi kesalahan internal pada server. Silakan coba kembali.", "error")
    return redirect(url_for("index"))


@app.route("/", methods=["GET"])
def index():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()

    has_filter = any(
        [
            bool(q),
            bool(category and category != "Semua"),
            bool(date_from),
            bool(date_to),
        ]
    )

    total_all_photos = database.count_photos()
    photos = database.search_photos(
        keyword=q or None,
        category=category or None,
        date_from=date_from or None,
        date_to=date_to or None,
    )

    bucket_stats = {"object_count": total_all_photos, "total_bytes": 0}
    try:
        bucket_stats = storage.get_bucket_stats()
        for photo in photos:
            photo["image_url"] = storage.get_presigned_url(photo["object_key"])
    except (ClientError, BotoCoreError, Exception):
        flash(
            "Tidak dapat terhubung ke object storage MinIO. Pastikan container MinIO sedang berjalan.",
            "error",
        )
        for photo in photos:
            photo["image_url"] = ""

    return render_template(
        "index.html",
        photos=photos,
        total_all_photos=total_all_photos,
        bucket_stats=bucket_stats,
        q=q,
        selected_category=category or "Semua",
        date_from=date_from,
        date_to=date_to,
        has_filter=has_filter,
    )


@app.route("/upload", methods=["GET", "POST"])
def upload():
    form_data = {
        "title": "",
        "description": "",
        "tags": "",
        "category": config.CATEGORIES[0],
    }

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        raw_tags = request.form.get("tags", "").strip()
        category = request.form.get("category", config.CATEGORIES[0]).strip()

        form_data = {
            "title": title,
            "description": description,
            "tags": raw_tags,
            "category": category if category in config.CATEGORIES else config.CATEGORIES[0],
        }

        if not title:
            flash("Judul foto wajib diisi.", "error")
            return render_template("upload.html", form=form_data), 400

        if category not in config.CATEGORIES:
            flash("Kategori yang dipilih tidak valid.", "error")
            return render_template("upload.html", form=form_data), 400

        uploaded_file = request.files.get("photo")
        if not uploaded_file or not uploaded_file.filename:
            flash("Silakan pilih file foto terlebih dahulu.", "error")
            return render_template("upload.html", form=form_data), 400

        original_filename = uploaded_file.filename.strip()
        ext = (
            original_filename.rsplit(".", 1)[-1].lower()
            if "." in original_filename
            else ""
        )
        if ext not in config.ALLOWED_EXTENSIONS:
            allowed_label = ", ".join(sorted(e.upper() for e in config.ALLOWED_EXTENSIONS))
            flash(
                f"Format file tidak didukung. Gunakan format gambar ({allowed_label}).",
                "error",
            )
            return render_template("upload.html", form=form_data), 400

        raw_bytes = uploaded_file.read()
        if not raw_bytes:
            flash("File foto kosong.", "error")
            return render_template("upload.html", form=form_data), 400

        if len(raw_bytes) > config.MAX_CONTENT_LENGTH:
            flash(
                f"Ukuran file melebihi batas maksimal {config.MAX_UPLOAD_MB} MB.",
                "error",
            )
            return render_template("upload.html", form=form_data), 400

        try:
            (
                stored_bytes,
                stored_ext,
                content_type,
                width,
                height,
                taken_at,
                camera,
            ) = process_uploaded_image(raw_bytes, ext)
        except (UnidentifiedImageError, OSError, ValueError):
            flash(
                "File yang diupload bukan gambar yang valid atau datanya rusak.",
                "error",
            )
            return render_template("upload.html", form=form_data), 400

        now = datetime.now()
        uploaded_at = now.isoformat(timespec="seconds")
        normalized_tags = normalize_tags(raw_tags)
        object_key = f"photos/{now:%Y/%m}/{uuid.uuid4()}.{stored_ext}"

        minio_metadata = {
            "title": title,
            "tags": normalized_tags,
            "category": category,
            "original-filename": original_filename,
            "uploaded-at": uploaded_at,
        }

        try:
            storage.ensure_bucket()
            storage.upload_image(
                file_bytes=stored_bytes,
                object_key=object_key,
                content_type=content_type,
                user_metadata=minio_metadata,
            )
        except (ClientError, BotoCoreError, Exception):
            flash(
                "Gagal menyimpan foto ke object storage MinIO. Pastikan layanan MinIO aktif.",
                "error",
            )
            return render_template("upload.html", form=form_data), 500

        try:
            photo_id = database.insert_photo(
                {
                    "object_key": object_key,
                    "bucket": config.MINIO_BUCKET,
                    "original_filename": original_filename,
                    "title": title,
                    "description": description or None,
                    "tags": normalized_tags or None,
                    "category": category,
                    "content_type": content_type,
                    "size_bytes": len(stored_bytes),
                    "width": width,
                    "height": height,
                    "taken_at": taken_at,
                    "camera": camera,
                    "uploaded_at": uploaded_at,
                    "updated_at": None,
                }
            )
        except Exception:
            # Rollback: hapus objek dari MinIO bila penyimpanan database gagal
            try:
                storage.delete_image(object_key)
            except Exception:
                pass
            flash(
                "Gagal menyimpan metadata ke database. Objek di storage telah dibatalkan.",
                "error",
            )
            return render_template("upload.html", form=form_data), 500

        flash("Foto berhasil diupload ke object storage.", "success")
        return redirect(url_for("detail", photo_id=photo_id))

    return render_template("upload.html", form=form_data)


@app.route("/photo/<int:photo_id>", methods=["GET"])
def detail(photo_id: int):
    photo = database.get_photo(photo_id)
    if not photo:
        flash("Foto tidak ditemukan.", "error")
        return redirect(url_for("index"))

    object_info = None
    image_url = ""
    try:
        object_info = storage.get_object_metadata(photo["object_key"])
        image_url = storage.get_presigned_url(photo["object_key"])
    except (ClientError, BotoCoreError, Exception):
        flash(
            "Gagal memuat metadata objek langsung dari MinIO. Pastikan objek masih tersedia.",
            "error",
        )

    return render_template(
        "detail.html",
        photo=photo,
        object_info=object_info,
        image_url=image_url,
    )


@app.route("/photo/<int:photo_id>/edit", methods=["GET", "POST"])
def edit(photo_id: int):
    photo = database.get_photo(photo_id)
    if not photo:
        flash("Foto tidak ditemukan.", "error")
        return redirect(url_for("index"))

    try:
        image_url = storage.get_presigned_url(photo["object_key"])
    except (ClientError, BotoCoreError, Exception):
        image_url = ""

    form_data = {
        "title": photo["title"],
        "description": photo["description"] or "",
        "tags": ", ".join(split_tags(photo["tags"])),
        "category": photo["category"],
    }

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        raw_tags = request.form.get("tags", "").strip()
        category = request.form.get("category", photo["category"]).strip()

        form_data = {
            "title": title,
            "description": description,
            "tags": raw_tags,
            "category": category if category in config.CATEGORIES else photo["category"],
        }

        if not title:
            flash("Judul foto wajib diisi.", "error")
            return (
                render_template(
                    "edit.html",
                    photo=photo,
                    image_url=image_url,
                    form=form_data,
                ),
                400,
            )

        if category not in config.CATEGORIES:
            flash("Kategori yang dipilih tidak valid.", "error")
            return (
                render_template(
                    "edit.html",
                    photo=photo,
                    image_url=image_url,
                    form=form_data,
                ),
                400,
            )

        normalized_tags = normalize_tags(raw_tags)
        updated_at = datetime.now().isoformat(timespec="seconds")

        new_minio_meta = {
            "title": title,
            "tags": normalized_tags,
            "category": category,
            "original-filename": photo["original_filename"],
            "uploaded-at": photo["uploaded_at"],
            "updated-at": updated_at,
        }

        # Update MinIO terlebih dahulu: jika gagal, database tidak diubah
        try:
            storage.update_metadata(photo["object_key"], new_minio_meta)
        except (ClientError, BotoCoreError, Exception):
            flash(
                "Gagal memperbarui metadata objek di MinIO. Perubahan dibatalkan.",
                "error",
            )
            return (
                render_template(
                    "edit.html",
                    photo=photo,
                    image_url=image_url,
                    form=form_data,
                ),
                500,
            )

        database.update_photo(
            photo_id=photo_id,
            title=title,
            description=description or None,
            tags=normalized_tags or None,
            category=category,
            updated_at=updated_at,
        )

        flash("Metadata foto berhasil diperbarui di database dan MinIO.", "success")
        return redirect(url_for("detail", photo_id=photo_id))

    return render_template(
        "edit.html",
        photo=photo,
        image_url=image_url,
        form=form_data,
    )


@app.route("/photo/<int:photo_id>/delete", methods=["POST"])
def delete(photo_id: int):
    photo = database.get_photo(photo_id)
    if not photo:
        flash("Foto tidak ditemukan.", "error")
        return redirect(url_for("index"))

    try:
        storage.delete_image(photo["object_key"])
    except (ClientError, BotoCoreError, Exception):
        flash("Gagal menghapus objek dari MinIO. Silakan coba lagi.", "error")
        return redirect(url_for("detail", photo_id=photo_id))

    database.delete_photo(photo_id)
    flash("Foto berhasil dihapus dari object storage dan database.", "success")
    return redirect(url_for("index"))


@app.route("/health", methods=["GET"])
def health():
    minio_ok = storage.is_alive()
    db_ok = False
    try:
        database.count_photos()
        db_ok = True
    except Exception:
        db_ok = False

    overall_ok = minio_ok and db_ok
    payload = {
        "status": "ok" if overall_ok else "error",
        "minio": "ok" if minio_ok else "error",
        "database": "ok" if db_ok else "error",
        "bucket": config.MINIO_BUCKET,
    }
    return jsonify(payload), (200 if overall_ok else 503)


def bootstrap() -> None:
    """Inisialisasi tabel SQLite dan pastikan bucket MinIO siap sebelum server jalan."""
    database.init_db()
    try:
        storage.ensure_bucket()
    except (ClientError, BotoCoreError, Exception):
        print("MinIO belum berjalan. Jalankan: docker compose up -d", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    bootstrap()
    app.run(host="127.0.0.1", port=5001, debug=True)
