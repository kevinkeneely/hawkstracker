"""
Thin wrapper around the official Vercel Blob Python SDK (vercel-blob).

Centralizes our Blob defaults in one place so every uploader behaves
the same way:
  access: "public"            - store is public, frontend fetches direct URLs
  add_random_suffix: False    - predictable paths (boxscores/<gid>.json)
  allow_overwrite: True       - live games update; re-upload is cheap
  content_type: application/json  - we only upload JSON

Reads BLOB_READ_WRITE_TOKEN from .env via python-dotenv.

Public API:
    upload_json(pathname, data)  -> str (the public URL)
    blob_exists(pathname)        -> bool
"""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from vercel.blob.sync import put_blob, head_blob, query_blobs
from vercel.blob.errors import BlobNotFoundError

# Load .env from the project root, regardless of where this module is
# imported from. load_dotenv is idempotent, so calling it on every import
# is harmless. python-dotenv just reads KEY=value lines and injects them
# into os.environ so the Vercel SDK (which reads env vars internally)
# picks them up.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_PROJECT_ROOT / ".env")

if not os.environ.get("BLOB_READ_WRITE_TOKEN"):
    raise RuntimeError(
        "BLOB_READ_WRITE_TOKEN not set. "
        "Check that .env exists in the project root and contains the token."
    )


def upload_json(pathname: str, data) -> str:
    """Upload a dict or list as JSON to Blob. Returns the public URL."""
    body = json.dumps(data).encode("utf-8")
    result = put_blob(
        pathname,
        body,
        access="public",
        add_random_suffix=False,
        allow_overwrite=True,
        content_type="application/json",
    )
    return result.url


def blob_exists(pathname: str) -> bool:
    """Return True iff a blob exists at the given pathname. Never raises."""
    try:
        head_blob(pathname)
        return True
    except BlobNotFoundError:
        return False

def list_blob_paths(prefix: str) -> set[str]:
    """Return the set of all blob pathnames under `prefix`.

    One paginated listing call (up to 1000 blobs per page) instead of
    per-blob HEAD requests. Use this instead of blob_exists() when you
    need to check many paths at once (backfills, migrations), since
    per-item HEADs hit Vercel's rate limit around 2k+ requests.
    """
    return {b.pathname for b in query_blobs(prefix=prefix)}

