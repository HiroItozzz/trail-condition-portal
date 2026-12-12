"""外部由来URL（LLM出力・RSS）のサニタイズのテスト"""

import pytest
from pydantic import ValidationError

from trail_status.services.blog_fetcher import BlogFetcher
from trail_status.services.types import ConditionSchemaAi, ConditionSchemaAiList
from trail_status.services.url_utils import sanitize_http_url


@pytest.mark.parametrize(
    "value",
    [
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "  javascript:alert(1)",
        "\tjavascript:alert(1)",
        "java\nscript:alert(1)",
        "\x01javascript:alert(1)",
        "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
        "vbscript:msgbox(1)",
        "file:///etc/passwd",
        "ftp://example.com/a.pdf",
        "//example.com/a.pdf",
        "/relative/a.pdf",
        "www.example.com/a.pdf",
        "https:///no-host",
        "https://:80/x",
        "https://user@/x",
        "https://@/",
        "https://:/",
        "https://example.com:99999/",
        "https://example.com:abc/",
        "http://[::1",
        "",
        "   ",
        None,
        123,
    ],
)
def test_sanitize_rejects_non_http_urls(value):
    assert sanitize_http_url(value) == ""


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://example.com/a.pdf", "https://example.com/a.pdf"),
        ("http://example.com/a?x=1#y", "http://example.com/a?x=1#y"),
        ("HTTPS://Example.com/A", "HTTPS://Example.com/A"),
        ("  https://example.com/a.pdf \n", "https://example.com/a.pdf"),
    ],
)
def test_sanitize_keeps_http_urls(value, expected):
    assert sanitize_http_url(value) == expected


def _record(reference_url: str) -> dict:
    return {
        "trail_name": "鴨沢ルート",
        "mountain_name_raw": "雲取山",
        "title": "落石注意",
        "description": "大雨の影響で落石が発生",
        "reported_at": "2025-01-02",
        "status": "HAZARD",
        "area": "OKUTAMA",
        "reference_url": reference_url,
    }


def test_schema_blanks_javascript_url_without_failing():
    """不正URLは空文字になるだけで、応答全体は不合格にならない（リトライを誘発しない）"""
    validated = ConditionSchemaAiList.model_validate(
        {"trail_condition_records": [_record("javascript:alert(1)"), _record("https://example.com/a.pdf")]}
    )
    bad, good = validated.trail_condition_records
    assert bad.reference_url == ""
    assert bad.trail_name == "鴨沢ルート"
    assert good.reference_url == "https://example.com/a.pdf"


def test_schema_blanks_too_long_url_without_failing():
    """max_length(500)超のURLもValidationErrorにせず空文字にする（リトライを誘発しない）"""
    long_url = "https://example.com/" + "a" * 600
    validated = ConditionSchemaAiList.model_validate(
        {"trail_condition_records": [_record(long_url), _record("https://example.com/a.pdf")]}
    )
    bad, good = validated.trail_condition_records
    assert bad.reference_url == ""
    assert good.reference_url == "https://example.com/a.pdf"


def test_schema_keeps_url_at_max_length():
    url = "https://example.com/" + "a" * (500 - len("https://example.com/"))
    assert len(url) == 500
    validated = ConditionSchemaAi.model_validate(_record(url))
    assert validated.reference_url == url


def test_schema_rejects_non_string_reference_url():
    """文字列以外は握りつぶさず、従来どおり型エラーにする"""
    with pytest.raises(ValidationError):
        ConditionSchemaAi.model_validate(_record(123))


def test_schema_default_reference_url_is_empty():
    record = _record("")
    del record["reference_url"]
    assert ConditionSchemaAi.model_validate(record).reference_url == ""


RSS_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>t</title>
<item><title>{title}</title><description>summary</description>
<link>{link}</link><pubDate>Mon, 01 Dec 2025 00:00:00 +0000</pubDate></item>
</channel></rss>"""


def test_parse_feed_skips_entry_with_non_http_link():
    xml = RSS_TEMPLATE.format(title="悪意ある記事", link="javascript:alert(1)")
    assert BlogFetcher._parse_feed(xml) == []


def test_parse_feed_keeps_entry_with_https_link():
    xml = RSS_TEMPLATE.format(title="通常記事", link="https://example.com/post/1")
    feeds = BlogFetcher._parse_feed(xml)
    assert [f.url for f in feeds] == ["https://example.com/post/1"]
