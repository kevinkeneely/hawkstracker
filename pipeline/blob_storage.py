"""
Thin wrapper around Cloudflare R2 object storage using the boto3 S3 SDK.

R2 is S3-compatible, so we point boto3 at R2's endpoint URL and use
standard S3 operations (put_object, head_object, list_objects_v2).

Centralizes our upload defaults in one place so every caller behaves
the same way:
  content_type: application/json  - we only upload JSON
  overwrite is the default        - put_object replaces unconditionally,
                                    which suits live games where a box
                                    score file is re-uploaded as the
                                    game progresses

Reads from .env via python-dotenv:
  R2_ACCESS_KEY_ID       - S3 API access key for our R2 bucket
  R2_SECRET_ACCESS_KEY   - corresponding secret
  R2_ACCOUNT_ID          - Cloudflare account id (hex, from the R2 endpoint URL)
  R2_BUCKET_NAME         - the bucket to read/write ('hawkstracker-boxscores')

Public read URL base is hardcoded below; it never changes for a given
bucket. If you rotate to a new bucket you must update both this constant
AND app/src/lib/blob.js (the frontend's copy).

Public API (unchanged from the old Vercel Blob wrapper so callers don't
need to change):
    upload_json(pathname, data)  -> str (the public URL of the uploaded blob)
    blob_exists(pathname)        -> bool
    list_blob_paths(prefix)      -> set[str]
"""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

# Load .env from the project root, regardless of where this module is
# imported from. load_dotenv is idempotent and safe to call on every import.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_PROJECT_ROOT / ".env")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
_ACCESS_KEY_ID     = os.environ.get("R2_ACCESS_KEY_ID")
_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY")
_ACCOUNT_ID        = os.environ.get("R2_ACCOUNT_ID")
_BUCKET_NAME       = os.environ.get("R2_BUCKET_NAME")

for name, value in [
    ("R2_ACCESS_KEY_ID", _ACCESS_KEY_ID),
    ("R2_SECRET_ACCESS_KEY", _SECRET_ACCESS_KEY),
    ("R2_ACCOUNT_ID", _ACCOUNT_ID),
    ("R2_BUCKET_NAME", _BUCKET_NAME),
]:
    if not value:
        raise RuntimeError(
            f"{name} not set. Check that .env exists in the project root "
            f"and contains all four R2_* variables."
        )

# Public URL base for reading uploaded objects from the browser. Derived
# from Cloudflare's r2.dev subdomain for this specific bucket. See the
# bucket's Settings -> Public Development URL section in the Cloudflare
# dashboard.
R2_PUBLIC_URL_BASE = "https://pub-1576a7e81e164bd5bf0379f1754125c8.r2.dev"

# ---------------------------------------------------------------------------
# S3 client
# ---------------------------------------------------------------------------
# region_name='auto' is R2's convention (no real regions like AWS).
# signature_version='s3v4' is required for R2 compatibility.
_s3 = boto3.client(
    "s3",
    endpoint_url=f"https://{_ACCOUNT_ID}.r2.cloudflarestorage.com",
    aws_access_key_id=_ACCESS_KEY_ID,
    aws_secret_access_key=_SECRET_ACCESS_KEY,
    region_name="auto",
    config=Config(signature_version="s3v4"),
)


def upload_json(pathname: str, data) -> str:
    """Upload a dict or list as JSON to R2. Returns the public URL."""
    body = json.dumps(data).encode("utf-8")
    _s3.put_object(
        Bucket=_BUCKET_NAME,
        Key=pathname,
        Body=body,
        ContentType="application/json",
    )
    return f"{R2_PUBLIC_URL_BASE}/{pathname}"


def blob_exists(pathname: str) -> bool:
    """Return True iff an object exists at the given key. Never raises."""
    try:
        _s3.head_object(Bucket=_BUCKET_NAME, Key=pathname)
        return True
    except ClientError as e:
        # S3-compatible stores return 404 for missing keys. Treat that
        # as "doesn't exist"; re-raise anything else (auth error, etc.)
        # so we don't silently swallow real problems.
        code = e.response.get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def list_blob_paths(prefix: str) -> set[str]:
    """Return the set of all object keys under `prefix`.

    Uses boto3's paginator so it transparently handles R2's pagination
    (max 1000 keys per page). One bulk listing beats per-item HEADs
    both in latency and in R2 Class A operation count.
    """
    paginator = _s3.get_paginator("list_objects_v2")
    paths: set[str] = set()
    for page in paginator.paginate(Bucket=_BUCKET_NAME, Prefix=prefix):
        for obj in page.get("Contents", []):
            paths.add(obj["Key"])
    return paths
