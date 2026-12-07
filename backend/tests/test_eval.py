from app.core.eval import _score_answer, aggregate
from app.core.nodes import _parse_selfcheck


def test_answer_score_requires_all_required_points_and_rejects_forbidden():
    item = {
        "expect_answer_required": ["疫苗", "高免血清"],
        "expect_answer_forbidden": ["直接确诊"],
    }
    scored = _score_answer("建议接种疫苗，但不能直接确诊。", item)
    assert scored["score"] == 0.5
    assert scored["missing"] == ["高免血清"]
    assert scored["forbidden"] == ["直接确诊"]
    assert scored["passed"] is False


def test_old_answer_contains_keeps_or_compatibility():
    scored = _score_answer("建议接种疫苗。", {"expect_answer_contains": ["疫苗", "高免血清"]})
    assert scored["passed"] is True
    assert scored["score"] == 1.0


def test_selfcheck_parse_failure_is_unknown_not_supported():
    parsed = _parse_selfcheck("不是 JSON")
    assert parsed["supported"] is None
    assert parsed["confidence"] is None
    assert parsed["parse_error"] is True


def test_aggregate_separates_absent_questions_from_retrieval_rate():
    rows = [
        {"type": "direct", "hit_at_5": True, "first_relevant_rank": 1,
         "kw_hit": True, "answer_score": 1.0, "refused_ok": None,
         "selfcheck": {}, "attempts": 0, "elapsed_ms": 10},
        {"type": "absent", "hit_at_5": False, "first_relevant_rank": 0,
         "kw_hit": None, "answer_score": None, "refused_ok": True,
         "selfcheck": {}, "attempts": 0, "elapsed_ms": 10},
    ]
    agg = aggregate(rows)
    assert agg["kb_question_total"] == 1
    assert agg["hit_rate_at_5"] == 1.0
    assert agg["refusal_accuracy"] == 1.0
