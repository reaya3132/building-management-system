"""The company stamp source: private S3 when configured, the local file otherwise."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from backend.core.config import settings
from backend.services import company_assets as company_stamp
from backend.services.collection_statement_pdf import LOGO_PATH, STAMP_PATH, render_statement_pdf


class _FakeS3:
    def __init__(self, content):
        self.content = content
        self.keys = []

    def get_file_content(self, key):
        self.keys.append(key)
        return self.content


@pytest.mark.asyncio
class TestLoadCompanyStamp:
    async def test_local_file_without_a_key(self, monkeypatch):
        monkeypatch.setattr(settings, "COMPANY_STAMP_S3_KEY", "")
        assert await company_stamp.load_company_stamp() == STAMP_PATH

    async def test_reads_the_configured_s3_object(self, monkeypatch):
        s3 = _FakeS3(b"image")
        monkeypatch.setattr(settings, "COMPANY_STAMP_S3_KEY", "company-assets/stamp.png")
        monkeypatch.setattr(company_stamp, "get_s3_service", lambda: s3)
        assert await company_stamp.load_company_stamp() == b"image"
        assert s3.keys == ["company-assets/stamp.png"]

    async def test_a_failed_read_gives_no_stamp(self, monkeypatch):
        monkeypatch.setattr(settings, "COMPANY_STAMP_S3_KEY", "company-assets/stamp.png")
        monkeypatch.setattr(company_stamp, "get_s3_service", lambda: _FakeS3(None))
        assert await company_stamp.load_company_stamp() is None


@pytest.mark.asyncio
class TestLoadCompanyLogo:
    @pytest.fixture(autouse=True)
    def _clean(self):
        company_stamp._logo_cache.clear()
        yield
        company_stamp._logo_cache.clear()

    async def test_local_file_without_a_key(self, monkeypatch):
        monkeypatch.setattr(settings, "COMPANY_LOGO_S3_KEY", "")
        assert await company_stamp.load_company_logo() == LOGO_PATH

    async def test_reads_s3_once_then_serves_from_memory(self, monkeypatch):
        s3 = _FakeS3(b"logo")
        monkeypatch.setattr(settings, "COMPANY_LOGO_S3_KEY", "company-assets/logo.png")
        monkeypatch.setattr(company_stamp, "get_s3_service", lambda: s3)
        assert await company_stamp.load_company_logo() == b"logo"
        assert await company_stamp.load_company_logo() == b"logo"
        assert s3.keys == ["company-assets/logo.png"]

    async def test_a_failed_read_falls_back_to_the_shipped_logo(self, monkeypatch):
        monkeypatch.setattr(settings, "COMPANY_LOGO_S3_KEY", "company-assets/logo.png")
        monkeypatch.setattr(company_stamp, "get_s3_service", lambda: _FakeS3(None))
        assert await company_stamp.load_company_logo() == LOGO_PATH

    async def test_an_expired_copy_is_still_used_when_the_refresh_fails(self, monkeypatch):
        monkeypatch.setattr(settings, "COMPANY_LOGO_S3_KEY", "company-assets/logo.png")
        monkeypatch.setattr(company_stamp, "get_s3_service", lambda: _FakeS3(b"logo"))
        await company_stamp.load_company_logo()
        key = "company-assets/logo.png"
        company_stamp._logo_cache[key] = (company_stamp._logo_cache[key][0] - 10_000, b"logo")
        monkeypatch.setattr(company_stamp, "get_s3_service", lambda: _FakeS3(None))
        assert await company_stamp.load_company_logo() == b"logo"


@pytest.mark.parametrize("source", [None, b"not an image"])
def test_the_statement_is_produced_without_a_usable_image(source):
    content = render_statement_pdf(billing_month=date(2026, 10, 1), project="א", lines=[],
                                   total=Decimal("0"), stamp_source=source, logo_source=source)
    assert content.startswith(b"%PDF")
