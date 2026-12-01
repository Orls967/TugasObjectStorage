from urllib.parse import quote, unquote
import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

import config

# Karakter ASCII aman yang tetap mudah dibaca langsung di MinIO Console
_SAFE_META_CHARS = " ,-_.:/@"


def _encode_metadata(user_metadata: dict[str, str]) -> dict[str, str]:
    """Pastikan seluruh nilai metadata S3 murni ASCII (URL-encoded untuk karakter non-ASCII)."""
    encoded: dict[str, str] = {}
    for key, value in (user_metadata or {}).items():
        if value is None:
            continue
        clean_key = str(key).strip().lower()
        clean_val = str(value).strip()
        encoded[clean_key] = quote(clean_val, safe=_SAFE_META_CHARS)
    return encoded


def _decode_metadata(raw_metadata: dict[str, str]) -> dict[str, str]:
    """Kembalikan nilai metadata S3 yang telah di-encode ke teks UTF-8 asli."""
    decoded: dict[str, str] = {}
    for key, value in (raw_metadata or {}).items():
        decoded[str(key).lower()] = unquote(str(value))
    return decoded


def get_client():
    """Buat boto3 S3 client ke MinIO dengan signature v4 dan path-style addressing."""
    return boto3.client(
        "s3",
        endpoint_url=config.MINIO_ENDPOINT,
        aws_access_key_id=config.MINIO_ROOT_USER,
        aws_secret_access_key=config.MINIO_ROOT_PASSWORD,
        region_name=config.MINIO_REGION,
        config=BotoConfig(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=15,
            retries={"max_attempts": 2},
        ),
    )


def ensure_bucket() -> None:
    """Pastikan bucket tersedia di MinIO; buat otomatis jika belum ada."""
    client = get_client()
    try:
        client.head_bucket(Bucket=config.MINIO_BUCKET)
    except ClientError as exc:
        error_code = str(exc.response.get("Error", {}).get("Code", ""))
        if error_code in {"404", "NoSuchBucket", "NotFound"}:
            client.create_bucket(Bucket=config.MINIO_BUCKET)
        else:
            raise


def upload_image(
    file_bytes: bytes,
    object_key: str,
    content_type: str,
    user_metadata: dict[str, str],
) -> None:
    """Simpan objek gambar beserta user metadata (x-amz-meta-*) ke MinIO."""
    client = get_client()
    client.put_object(
        Bucket=config.MINIO_BUCKET,
        Key=object_key,
        Body=file_bytes,
        ContentType=content_type,
        Metadata=_encode_metadata(user_metadata),
    )


def update_metadata(object_key: str, new_metadata: dict[str, str]) -> None:
    """Perbarui user metadata objek di MinIO tanpa mengubah isi file.

    Pada protokol S3/MinIO, objek bersifat immutable sehingga metadata tidak bisa
    diubah langsung di tempat (in-place PATCH tidak tersedia). Cara resminya adalah
    melakukan copy_object dari key yang sama ke key yang sama dengan
    MetadataDirective='REPLACE' dan mempertahankan ContentType asli. Isi biner file
    dan ETag tetap sama, hanya header x-amz-meta-* yang diganti.
    """
    client = get_client()
    head = client.head_object(Bucket=config.MINIO_BUCKET, Key=object_key)
    content_type = head.get("ContentType", "application/octet-stream")
    existing_metadata = _decode_metadata(head.get("Metadata", {}))
    merged_metadata = {**existing_metadata, **(new_metadata or {})}

    client.copy_object(
        Bucket=config.MINIO_BUCKET,
        Key=object_key,
        CopySource={"Bucket": config.MINIO_BUCKET, "Key": object_key},
        ContentType=content_type,
        Metadata=_encode_metadata(merged_metadata),
        MetadataDirective="REPLACE",
    )


def get_presigned_url(object_key: str, expires: int = 3600) -> str:
    """Buat presigned URL sementara untuk mengakses objek gambar dari browser."""
    client = get_client()
    return client.generate_presigned_url(
        "get_object",
        Params={"Bucket": config.MINIO_BUCKET, "Key": object_key},
        ExpiresIn=expires,
    )


def get_object_metadata(object_key: str) -> dict:
    """Ambil informasi teknis dan user metadata langsung dari MinIO lewat head_object."""
    client = get_client()
    resp = client.head_object(Bucket=config.MINIO_BUCKET, Key=object_key)
    raw_meta = resp.get("Metadata", {})
    return {
        "size_bytes": resp.get("ContentLength", 0),
        "content_type": resp.get("ContentType", ""),
        "etag": resp.get("ETag", "").strip('"'),
        "last_modified": resp.get("LastModified"),
        "metadata": _decode_metadata(raw_meta),
        "raw_metadata": raw_meta,
    }


def delete_image(object_key: str) -> None:
    """Hapus objek gambar dari bucket MinIO."""
    client = get_client()
    client.delete_object(Bucket=config.MINIO_BUCKET, Key=object_key)


def get_bucket_stats() -> dict[str, int]:
    """Hitung jumlah objek dan total ukuran di bucket memakai paginator list_objects_v2."""
    client = get_client()
    paginator = client.get_paginator("list_objects_v2")
    object_count = 0
    total_bytes = 0
    for page in paginator.paginate(Bucket=config.MINIO_BUCKET):
        for obj in page.get("Contents", []):
            object_count += 1
            total_bytes += int(obj.get("Size", 0))
    return {
        "object_count": object_count,
        "total_bytes": total_bytes,
    }


def is_alive() -> bool:
    """Cek apakah layanan MinIO dan bucket dapat diakses."""
    try:
        client = get_client()
        client.head_bucket(Bucket=config.MINIO_BUCKET)
        return True
    except (ClientError, BotoCoreError, Exception):
        return False
