"""外部由来URL（LLM出力・RSSフィード）のサニタイズ用ユーティリティ"""

from urllib.parse import urlsplit

ALLOWED_URL_SCHEMES = frozenset({"http", "https"})


def sanitize_http_url(value: object) -> str:
    """http / https のURLだけを通し、それ以外は空文字を返す。

    `javascript:` `data:` `vbscript:` などのスキームや、スキーム・ホスト名を持たない値
    （相対パス、`www.example.com/...`、`https://:80/` 等）、不正なポートは空文字になる。許可リスト方式なので、
    大文字小文字の混在や制御文字を使った回避も通らない。

    Args:
        value: 検証するURL文字列

    Returns:
        str: 前後の空白を除いたURL。許可されない値なら空文字
    """
    if not isinstance(value, str):
        return ""
    url = value.strip()
    try:
        parts = urlsplit(url)
        _ = parts.port  # 不正なポート（範囲外・数字以外）はここでValueError
    except ValueError:
        return ""
    if parts.scheme.lower() not in ALLOWED_URL_SCHEMES or not parts.hostname:
        return ""
    return url
