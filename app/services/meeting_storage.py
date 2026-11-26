from __future__ import annotations

from app.config import SUPABASE_URL
from app.core.config import get_settings
from app.supabase_client import supabase


ALLOWED_MIME_TYPES = [
    'application/pdf',
    'application/msword',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.ms-excel',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'text/csv',
    'text/plain',
    'image/jpeg',
    'image/png',
]
SIGNED_URL_TTL_SECONDS = 300
_ready_buckets: set[str] = set()


def _storage_client():
    if supabase is None or not SUPABASE_URL:
        raise RuntimeError('Private meeting file storage is not configured')
    return supabase.storage


def _ensure_private_bucket():
    settings = get_settings()
    bucket = settings.supabase_mom_bucket
    if bucket in _ready_buckets:
        return supabase.storage.from_(bucket)

    storage = _storage_client()
    options = {
        'public': False,
        'file_size_limit': settings.mom_attachment_max_bytes,
        'allowed_mime_types': ALLOWED_MIME_TYPES,
    }
    try:
        storage.get_bucket(bucket)
    except Exception:
        try:
            storage.create_bucket(bucket, options=options)
        except Exception:
            # A concurrent app worker may have created the bucket first.
            storage.get_bucket(bucket)
    storage.update_bucket(bucket, options)
    _ready_buckets.add(bucket)
    return storage.from_(bucket)


def upload_private_file(path: str, content: bytes, mime_type: str) -> None:
    bucket = _ensure_private_bucket()
    bucket.upload(path, content, {'content-type': mime_type, 'upsert': 'false'})


def delete_private_file(path: str) -> None:
    settings = get_settings()
    _storage_client().from_(settings.supabase_mom_bucket).remove([path])


def create_private_download_url(path: str) -> str:
    settings = get_settings()
    response = _storage_client().from_(settings.supabase_mom_bucket).create_signed_url(
        path, SIGNED_URL_TTL_SECONDS, {'download': True}
    )
    if isinstance(response, dict):
        signed_url = response.get('signedURL') or response.get('signedUrl')
    else:
        signed_url = getattr(response, 'signedURL', None) or getattr(response, 'signedUrl', None)
    if not signed_url:
        raise RuntimeError('Storage did not return a signed download URL')
    return signed_url
