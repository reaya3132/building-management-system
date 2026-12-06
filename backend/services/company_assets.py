"""Where the company's images printed on PDFs come from.

With ``COMPANY_STAMP_S3_KEY`` / ``COMPANY_LOGO_S3_KEY`` set, the image is read
from the private S3 bucket, so replacing the object needs no deployment. Without
a key, the local file under ``backend/assets`` is used (development).

The stamp is read on every export; a failed read leaves the document unstamped
rather than using another image. The logo is kept in memory for an hour and, if
S3 cannot be read, the copy shipped with the code is used instead.
"""
from __future__ import annotations

import asyncio
import logging
import time

from backend.core.config import settings
from backend.services.collection_statement_pdf import LOGO_PATH, STAMP_PATH
from backend.services.file_url_resolver import get_s3_service

logger = logging.getLogger(__name__)

LOGO_CACHE_SECONDS = 3600
_logo_cache: dict[str, tuple[float, bytes]] = {}


async def _read_s3(key: str, what: str) -> bytes | None:
    try:
        content = await asyncio.to_thread(lambda: get_s3_service().get_file_content(key))
    except Exception:  # S3 is not configured
        logger.error("Could not read the company %s from S3", what, exc_info=True)
        return None
    if not content:
        logger.error("The company %s is missing or empty in S3: %s", what, key)
        return None
    return content


async def load_company_stamp() -> str | bytes | None:
    """The stamp's content or local path; None when the S3 read fails."""
    key = settings.COMPANY_STAMP_S3_KEY.strip()
    if not key:
        return STAMP_PATH
    return await _read_s3(key, "stamp")


async def load_company_logo() -> str | bytes:
    """The logo's content or local path (always something to print)."""
    key = settings.COMPANY_LOGO_S3_KEY.strip()
    if not key:
        return LOGO_PATH
    cached = _logo_cache.get(key)
    if cached and time.monotonic() - cached[0] < LOGO_CACHE_SECONDS:
        return cached[1]
    content = await _read_s3(key, "logo")
    if content is None:
        return cached[1] if cached else LOGO_PATH
    _logo_cache[key] = (time.monotonic(), content)
    return content
