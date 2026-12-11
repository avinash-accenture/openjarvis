# ruff: noqa: E501
"""`shield config set` saves lists and tables as TOML, not as text."""

import pytest

from shield.cli.config_cmd import _coerce_value, parse_container


@pytest.mark.parametrize(
    "typed,expected",
    [
        ('["Costco", "Trader Joe\'s"]', ["Costco", "Trader Joe's"]),
        ('["a@b.com"]', ["a@b.com"]),
        ("a@b.com, c@d.com", ["a@b.com", "c@d.com"]),
    ],
)
def test_lists(typed, expected):
    assert _coerce_value(typed, list) == expected


def test_tables():
    assert parse_container('{"priya@example.com" = "Priya"}', dict) == {"priya@example.com": "Priya"}
    assert parse_container('{"tj": "Trader Joe\'s"}', dict) == {"tj": "Trader Joe's"}
    with pytest.raises(ValueError):
        parse_container("not a table", dict)


def test_server_reads_old_text_values():
    from shield.server.remote_access import _as_list

    assert _as_list('["a@b.com"]') == ["a@b.com"]
    assert _as_list(["x@y.com"]) == ["x@y.com"]
