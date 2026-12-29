"""LLM抽出日付の妥当性検証のテスト

報告日より前の解消日（LLMの年の取り違え）は破棄され、
正当な過去日付や報告日のないレコードはそのまま保持されること。
"""

from datetime import date

from trail_status.services.types import ConditionSchemaAi, ConditionSchemaAiList


def _record(**overrides) -> dict:
    record = {
        "trail_name": "高尾山2号路〜6号路",
        "mountain_name_raw": "高尾山",
        "title": "年末年始夜間通行禁止",
        "description": "12月31日18:00から1月1日7:00まで夜間通行禁止",
        "reported_at": "2026-12-31",
        "resolved_at": "2027-01-01",
        "status": "CLOSURE",
        "area": "TAKAO",
    }
    record.update(overrides)
    return record


def test_resolved_at_before_reported_at_is_dropped():
    """観測されたバグ: 年末年始規制の解消日が2021年と抽出されたケース"""
    validated = ConditionSchemaAi.model_validate(_record(resolved_at="2021-01-01"))
    assert validated.resolved_at is None
    # レコード自体は残り、他の項目は保持される
    assert validated.reported_at == date(2026, 12, 31)
    assert validated.trail_name == "高尾山2号路〜6号路"


def test_bad_date_does_not_fail_whole_response():
    """1件の不正日付で応答全体が不合格にならない（リトライを誘発しない）"""
    validated = ConditionSchemaAiList.model_validate(
        {"trail_condition_records": [_record(resolved_at="2021-01-01"), _record()]}
    )
    bad, good = validated.trail_condition_records
    assert bad.resolved_at is None
    assert good.resolved_at == date(2027, 1, 1)


def test_year_rollover_resolved_at_is_kept():
    """年またぎの正しい解消日（翌年1月1日）は保持される"""
    validated = ConditionSchemaAi.model_validate(_record())
    assert validated.resolved_at == date(2027, 1, 1)


def test_same_day_resolved_at_is_kept():
    validated = ConditionSchemaAi.model_validate(_record(resolved_at="2026-12-31"))
    assert validated.resolved_at == date(2026, 12, 31)


def test_historical_dates_are_kept():
    """正当な過去のレコード（報告・解消とも過去）は書き換えない"""
    validated = ConditionSchemaAi.model_validate(
        _record(reported_at="2020-05-09", resolved_at="2021-01-01", status="CLEAR")
    )
    assert validated.reported_at == date(2020, 5, 9)
    assert validated.resolved_at == date(2021, 1, 1)


def test_resolved_at_without_reported_at_is_kept():
    """報告日がなければ判断材料がないため、そのまま保持する"""
    validated = ConditionSchemaAi.model_validate(_record(reported_at=None, resolved_at="2021-01-01"))
    assert validated.resolved_at == date(2021, 1, 1)


def test_missing_resolved_at_stays_none():
    validated = ConditionSchemaAi.model_validate(_record(resolved_at=None))
    assert validated.resolved_at is None
