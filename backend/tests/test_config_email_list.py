"""COLLECTION_DEFAULT_ASSIGNEE_EMAILS is parsed leniently: it is optional and a typo
must never stop the server from starting."""
import logging

import pytest

from backend.core.config import parse_email_list


@pytest.mark.parametrize("raw", [None, "", "   ", " , ,"])
def test_unset_or_empty_is_an_empty_list(raw):
    assert parse_email_list(raw) == []


def test_trims_lowercases_and_keeps_the_configured_order():
    assert parse_email_list(" B@X.com ,a@x.com") == ["b@x.com", "a@x.com"]


def test_drops_duplicates_keeping_the_first():
    assert parse_email_list("a@x.com, A@x.com ,b@x.com,a@x.com") == ["a@x.com", "b@x.com"]


def test_ignores_what_is_not_an_address_with_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        assert parse_email_list("a@x.com, not-an-email") == ["a@x.com"]
    assert "not-an-email" in caplog.text
