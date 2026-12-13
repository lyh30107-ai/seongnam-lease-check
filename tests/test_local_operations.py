"""Offline regressions for saved document, review and search workflows."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.core.agent.models import EXPERT, KST, NEED_INFO, QUICK, Step, Ticket
from app.core.agent.multilingual import LANGUAGES, SAMPLES, SUPPORTED_CASES, display_case, new_ticket
from app.core.agent.property_review import comparison, from_structured, pangyo
from app.core.agent.review_checks import approval_block, review_token
from app.core.agent.saved_cases import load_case, make_ticket
from app.core.agent.similar import search_history
from app.core.agent.store import Store
from app.ui.operations import cohort_metrics
from app.ui.revisions import revision_values


def test_offline_general_question_never_constructs_openai_client(monkeypatch):
    import openai
    from app.core.agent import handle
    monkeypatch.setenv("LEASE_OFFLINE", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "local-test-value")
    monkeypatch.setattr(openai, "OpenAI", lambda: pytest.fail("offline client initialization"))
    ticket = handle("성남시 소액임차인 보증금 기준이 얼마예요?", use_model=False)
    assert ticket.citations


def test_three_document_disagreement_and_two_document_ledger():
    sample = json.loads((Path(__file__).parent / "fixtures/sample_case.json").read_text())
    sample["registry"]["address"]["ho"] = "303호"
    rows = comparison(from_structured(sample))
    assert [r["항목"] for r in rows if r["대조 결과"] == "불일치"] == ["호"]
    saved = {r["항목"]: r for r in comparison(pangyo())}
    assert saved["건물명"]["대조 결과"] == saved["동"]["대조 결과"] == "일치"
    assert saved["동"]["건축물대장"] == "918동"
    assert (saved["주용도"]["건축물대장"], saved["주용도"]["대조 결과"]) == ("공동주택", "단일 출처")


def test_reopen_revision_with_stale_confirmation(tmp_path):
    path = tmp_path / "test.sqlite"
    db = Store(path)
    t = db.open_case("CASE-02")
    assert [revision_values(x) for x in t.steps if x.action == "기명 정정"] == [("류하니", "류하늬")] * 2
    updated = db.act(t.id, "편집", draft="감사합니다.\n" + t.draft, expected_version=review_token(t))
    with pytest.raises(ValueError):
        db.act(t.id, "승인", confirmed_version=review_token(t))
    db.db.close()
    assert revision_values(Store(path).get(t.id).steps[-1]) == (t.draft, updated.draft)


def test_distinct_metrics_kst_boundary():
    arrival = datetime(2026, 12, 11, 23, 59, tzinfo=KST)
    t = Ticket("문의", received_at=arrival, route=QUICK)
    t.steps = [Step(arrival + timedelta(minutes=n), "검토자", action)
               for n, action in ((1, "편집"), (2, "편집"), (3, "승인"), (5, "승인"))]
    metrics = cohort_metrics([t], days=7, as_of=arrival + timedelta(minutes=6))
    assert (metrics["count"], metrics["decided"], metrics["edited"], metrics["minutes"]) == (1, 1, 1, 3)
    assert cohort_metrics([t], days=1, as_of=arrival + timedelta(minutes=6))["count"] == 0


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("index,route", list(enumerate([QUICK, QUICK, QUICK, EXPERT, NEED_INFO])))
def test_languages_retain_route_and_citations(index, route, language):
    c = load_case(SUPPORTED_CASES[index])
    t = new_ticket(c, SAMPLES[language][index], language)
    assert t.route == route and bool(approval_block(t, c)) == (route != QUICK)
    visible = display_case(t, c)
    assert all(r["case_id"] == c["case_id"] for r in visible["evidence"])
    if route == QUICK:
        assert all(s["evidence_ids"] for s in visible["draft"]["sentences"])
        t.draft += " 999"
        assert approval_block(t, c)


def test_search_version_rank_and_field_isolation():
    c = load_case("CASE-01")
    question = "How much is the deposit?"
    approved = new_ticket(c, question, "en")
    approved.status = "승인"
    stale = new_ticket(c, "Please confirm the deposit", "en")
    stale.status, stale.source_version = "승인", "old"
    rows, answer = search_history(c, question, [stale, make_ticket("CASE-03"), approved], "en")
    assert rows[0]["source"] == "담당자 처리 · 승인"
    assert all(r["case_id"] == c["case_id"] and r["question"] != stale.text for r in rows)
    assert len(answer["sentences"]) == 1
    assert "150,000,000" in answer["sentences"][0]["sentence"]
    assert search_history(c, "보증금이 안전한가요?", [])[1] is None
    assert search_history(load_case("REAL-01"), "을구 3번은 몇 번을 말소했나요?", []) == ([], None)
    assert search_history(c, "CASE-03 보증금은 얼마인가요?", []) == ([], None)


@pytest.mark.parametrize("language", ["en", "vi"])
def test_cancellation_and_remaining_amount_in_selected_language(language):
    case = load_case("CASE-03")
    ticket = new_ticket(case, SAMPLES[language][2], language)
    cancel, cap = display_case(ticket, case)["draft"]["sentences"]
    assert "3" in cancel["sentence"] and "1" in cancel["sentence"]
    assert "60,000,000" in cap["sentence"] and "60,000,000" in cap["ko"]
    assert len(cancel["evidence_ids"]) == 2 and len(cap["evidence_ids"]) == 3


def test_recommendation_requires_approved_sentence_in_requested_language():
    case = load_case("CASE-01")
    question = "How much is the deposit?"
    ticket = new_ticket(case, question, "en")
    for status in ("검토 대기", "보완 요청", "이관"):
        ticket.status = status
        assert search_history(case, question, [ticket], "en") == ([], None)
    ticket.status = "승인"
    assert search_history(case, question, [ticket], "en")[1]["ticket_id"] == ticket.id
    assert not search_history(case, "Tiền đặt cọc là bao nhiêu?", [ticket], "vi")[1]
    assert not search_history(case, SAMPLES["en"][0], [ticket], "en")[1]
    ticket.draft += " INVALID"
    assert search_history(case, question, [ticket], "en") == ([], None)


@pytest.mark.parametrize("language,target,missing", [
    ("ko", "갑구 5번은 무엇을 말소했나요?", "을구 3번은 무엇을 말소했나요?"),
    ("en", "Which entry did entry 5 in section A cancel?", "Which entry did entry 3 in section B cancel?"),
    ("vi", "Mục số 5 trong phần A đã xóa mục nào?", "Mục số 3 trong phần B đã xóa mục nào?"),
])
def test_conflicted_rank_and_out_of_scope_rank_in_each_language(language, target, missing):
    case = load_case("REAL-01")
    assert new_ticket(case, target, language).route == EXPERT
    assert new_ticket(case, missing, language).route == NEED_INFO
