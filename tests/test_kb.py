"""지식베이스 조각과 검색의 기본 검증. 실행: pytest tests/test_kb.py"""
import pytest

from app.core.rag.index import get_kb
from app.core.rag.retrieve import by_rules, search
from tests.rag_eval.run_eval import evaluate


@pytest.fixture(scope="module")
def kb():
    return get_kb()


def test_rule_links_point_to_existing_chunks(kb):
    missing = {rid: [c for c in ids if c not in kb.by_id] for rid, ids in kb.rule_links.items()}
    assert not {rid: ids for rid, ids in missing.items() if ids}


def test_every_law_chunk_has_citation_fields(kb):
    for chunk in kb.chunks:
        if chunk.doc_id.startswith("law-"):
            assert chunk.effective_date and chunk.url and chunk.locator.startswith(("제", "부칙")), chunk.id


def test_r7_sources_carry_the_figures_and_region(kb):
    """R7 설명에 쓰는 조문의 금액과 성남시 권역이 원문대로 들어 있는지."""
    assert "과밀억제권역(서울특별시는 제외한다), 세종특별자치시, 용인시, 화성시 및 김포시: 1억4천500만원" in kb.by_id["law-decree-11"].text
    assert "과밀억제권역(서울특별시는 제외한다), 세종특별자치시, 용인시, 화성시 및 김포시: 4천800만원" in kb.by_id["law-decree-10"].text
    assert "\n9. 성남시\n" in kb.by_id["area-overcrowded"].text
    assert "담보물권을 취득한 자에 대해서는 종전의 규정에 따른다" in kb.by_id["law-decree-add-33254"].text


def test_by_rules_returns_linked_chunks(kb):
    result = by_rules(["R7", "R9", "없는규칙"])
    assert [c.id for c in result["R7"]][:3] == ["law-act-8", "law-decree-10", "law-decree-11"]
    assert result["R9"][0].id == "broker-act-18-2"
    assert result["없는규칙"] == []


def test_citation_is_built_from_metadata(kb):
    assert kb.by_id["law-act-8"].citation == "주택임대차보호법 제8조 (시행 2026-01-02)"
    # 시행일이 아닌 날짜는 무슨 날짜인지 표지를 붙인다
    assert kb.by_id["hug-terms-3"].citation == "HUG 전세보증금반환보증약관 제3조 (개정 2024-04-26)"
    assert kb.by_id["hug-guide-limit"].citation.endswith("상품 개요 · 보증한도 (조회 2026-12-08)")
    assert kb.by_id["area-overcrowded"].citation.endswith("(개정 2017-06-20)")


def test_r8_sources_carry_the_hug_ratios(kb):
    """R8 설명에 쓰는 HUG 기준의 비율이 원문대로 들어 있는지."""
    assert "■ 주택가격 x 전세가율(90%) – 선순위채권 등" in kb.by_id["hug-guide-limit"].text
    assert "② 선순위채권이 주택가격의 60% 이내일 것" in kb.by_id["hug-guide-cond-1"].text
    assert "수도권 7억 이하, 그 외 지역 5억원 이하" in kb.by_id["hug-guide-cond-2"].text
    assert "공동주택가격의 140%에 해당하는 금액" in kb.by_id["hug-guide-price-villa"].text
    assert "개별단독주택가격의 140%에 해당하는 금액" in kb.by_id["hug-guide-price-house"].text


def test_r5_sources_separate_housing_from_other_uses(kb):
    assert kb.by_id["bldg-use-1"].text.count("다가구주택") and "19세대" in kb.by_id["bldg-use-1"].text
    assert "다. 다세대주택: 주택으로 쓰는 1개 동의 바닥면적 합계가 1천제곱미터 미만이고, 층수가 4개 층 이하인 주택" in kb.by_id["bldg-use-2"].text
    assert "근린생활시설 등은 보증대상 주택이 아닙니다" in kb.by_id["hug-guide-target"].text


def test_selected_articles_only_and_no_deleted_article_lines(kb):
    """다섯 법령은 registry의 articles에 적은 조만 들어가고, '제N조 삭제' 줄이 앞 조문에 붙지 않는다."""
    ids = {c.id for c in kb.chunks if c.doc_id == "broker-act"}
    assert "broker-act-25-3" in ids and "broker-act-4" not in ids       # 제4조(자격시험)는 넣지 않았다
    assert not any(c.doc_id == "broker-act" and c.kind == "부칙" for c in kb.chunks)
    assert "삭제 <2014.1.28>" not in kb.by_id["broker-act-26"].text
    assert kb.by_id["broker-act-30"].citation == "공인중개사법 제30조 (시행 2026-08-28)"


def test_registry_reading_sources(kb):
    """R2~R4 설명에 쓰는 등기 조문의 핵심 문장."""
    assert "소유권에 관한 사항을 기록하는 갑구(甲區) 및 소유권 외의 권리에 관한 사항을 기록하는 을구(乙區)" in kb.by_id["reg-act-15"].text
    assert "같은 구(區)에서 한 등기 상호간에는 순위번호에 따르고, 다른 구에서 한 등기 상호간에는 접수번호에 따른다" in kb.by_id["reg-act-4"].text
    assert "1. 채권의 최고액" in kb.by_id["reg-act-75"].text
    assert "신탁원부를 통하여 신탁의 목적, 수익자, 신탁재산의 관리 및 처분에 관한 신탁 조항 등을 확인할 필요가 있음" in kb.by_id["reg-rule-139-4"].text


def test_civil_code_covers_contract_basics_but_not_rules_the_housing_act_overrides(kb):
    """민법은 뽑은 조만 들어가고, 주택임대차보호법이 따로 정한 조(차임증감·해지통고·묵시의 갱신)는 넣지 않는다."""
    ids = {c.id for c in kb.chunks if c.doc_id == "civil"}
    assert {"civil-565", "civil-567", "civil-623", "civil-640", "civil-357"} <= ids
    assert not ids & {"civil-628", "civil-635", "civil-636", "civil-639"}
    assert "교부자는 이를 포기하고 수령자는 그 배액을 상환하여 매매계약을 해제할 수 있다" in kb.by_id["civil-565"].text
    assert "본절의 규정은 매매 이외의 유상계약에 준용한다" in kb.by_id["civil-567"].text
    assert "차임연체액이 2기의 차임액에 달하는 때" in kb.by_id["civil-640"].text
    assert kb.by_id["civil-565"].citation == "민법 제565조 (시행 2026-03-17)"


def test_lease_reporting_sources(kb):
    """전월세 신고: 기한·대상 금액·확정일자 의제·과태료. 매매 신고 과태료 조각은 빠져 있어야 한다."""
    assert "임대차 계약의 체결일부터 30일 이내에" in kb.by_id["report-act-6-2"].text
    assert "보증금이 6천만원을 초과하거나 월 차임이 30만원을 초과하는 주택 임대차 계약" in kb.by_id["report-decree-4-3"].text
    assert "확정일자를 부여한 것으로 본다(임대차계약서가 제출된 경우로 한정한다)" in kb.by_id["report-act-6-5"].text
    assert "100만원 이하의 과태료" in kb.by_id["report-act-28.2"].text
    assert "report-act-28.1" not in kb.by_id and "3천만원" not in kb.by_id["report-act-28.2"].text


def test_small_deposit_history_chunk_matches_the_rule_table(kb):
    """R7 설명용 연혁표(정리본)의 금액이 규칙 엔진이 쓰는 표와 같아야 한다."""
    import yaml
    from app.core.rules.small_deposit import TABLE
    from scripts.kb.verify_small_deposit import won_text

    lines = kb.by_id["sd-hist-seongnam"].text.splitlines()
    for period in yaml.safe_load(TABLE.read_text(encoding="utf-8"))["periods"]:
        tier = next(t for t in period["tiers"] if t["key"] == period["seongnam"])
        y, m, d = (int(x) for x in period["from"].split("-"))
        line = next(l for l in lines if l.startswith(f"{y}.{m}.{d}."))
        assert f"보증금 {won_text(tier['tenant_max'], False)} 이하, 최우선변제 {won_text(tier['priority'], False)}까지 ({period['decree']})" in line
    assert "R7" in kb.rule_links and {"sd-hist-basis", "sd-hist-seongnam"} <= set(kb.rule_links["R7"])

    # 표의 마지막 구간(현행)은 현행 시행령 조문(06번 문서)의 금액과 같아야 한다
    from app.core.rules.small_deposit import seongnam_standard
    now = seongnam_standard(None)
    assert f"김포시: {won_text(now.tenant_max, False)}" in kb.by_id["law-decree-11"].text
    assert f"김포시: {won_text(now.priority, False)}" in kb.by_id["law-decree-10"].text


def test_every_rule_has_evidence(kb):
    result = by_rules([f"R{i}" for i in range(1, 11)])
    assert all(result[rid] for rid in result), [rid for rid in result if not result[rid]]


def test_housing_type_links_resolve(kb):
    result = by_rules(["R8", "row_multiplex", "non_residential"])
    assert "hug-guide-price-villa" in [c.id for c in result["row_multiplex"]]
    assert "bldg-use-4-geo" in [c.id for c in result["non_residential"]]
    assert result["R8"][0].id == "checklist-12"


def test_search_finds_expected_chunks_and_refuses_off_topic():
    summary = evaluate()
    assert summary["hit_at_4"] >= 0.9
    assert summary["refused"] == summary["refusable"]


def test_search_returns_nothing_found_for_empty_match():
    result = search("zzzz qqqq")
    assert not result.found and result.chunks == []


def test_contact_table_and_help_chunks_agree(kb):
    """상담 창구 조각의 전화번호·주소는 표(contacts.yaml)에 있는 것만. 웹으로만 확인한 번호는 조각에 넣지 않는다."""
    from app.core.rag.answer import PHONE
    from app.core.rag.contacts import all_contacts, contacts_for, fallback_contacts
    contacts = all_contacts()
    assert len({c.id for c in contacts}) == len(contacts)
    assert all(c.phone or c.url for c in contacts) and all(c.verified in ("document", "web") for c in contacts)
    text = kb.by_id["help-contacts"].text + kb.by_id["help-online"].text
    documented = " ".join(c.phone for c in contacts if c.phone and c.verified == "document")
    for phone in PHONE.findall(text):
        assert phone in documented, phone
    for c in contacts:
        if c.verified == "web" and c.phone:
            assert c.phone not in text, c.id
    assert {c.id for c in fallback_contacts()} == {"jeonse-damage-center", "mediation-call-center", "klac-legal-132"}
    assert "reb-seongnam-mediation" in {c.id for c in contacts_for("dispute")}
    assert all(c.verified == "document" for c in contacts_for("guarantee", "fraud", include_web=False))


def test_glossary_terms_have_evidence_and_can_be_looked_up(kb):
    from app.core.rag.glossary import all_terms, lookup, terms_in
    terms = all_terms()
    assert len({t.key for t in terms}) == len(terms) >= 30
    for term in terms:
        assert term.basis and all(b in kb.by_id for b in term.basis), term.key
        chunk = kb.by_id[term.chunk_id]
        assert term.plain in chunk.text and chunk.tier == "가이드", term.key
    assert lookup("근저당").key == lookup("근저당권").key == "geunjeodang"
    assert lookup("없는말") is None
    assert {"geunjeodang", "max-claim"} <= {t.key for t in terms_in("을구에 근저당권 설정, 채권최고액 금 2억원")}


def test_mediation_guide_and_cases(kb):
    assert "1644-5599" in kb.by_id["help-contacts"].text
    assert kb.by_id["med-process"].tier == "가이드"
    cases = [c for c in kb.chunks if c.doc_id == "case-klac"]
    assert len(cases) == 17 and all(c.tier == "사례" and c.kind == "조정사례" for c in cases)
    for c in cases:
        assert "[사건 개요]" in c.text and "[조정주문]" in c.text and "대한법률구조공단" in c.citation, c.id
    # 12번(스캔본)은 요약으로만: 조각마다 요약임을 밝히고, 원문은 쪽수를 단 한 줄만 인용한다
    summaries = [c for c in kb.chunks if c.doc_id == "case-reb"]
    if summaries:   # 재사용 조건을 확인하기 전까지 공개 저장소에는 이 요약을 올리지 않는다(.gitignore)
        assert len(summaries) == 14 and all(c.tier == "사례" for c in summaries)
        for c in summaries:
            assert "서비스가 요약한 글" in c.text and c.text.count("[원문 인용]") == 1 and "요약" in c.citation, c.id
        assert "8,490,000원" in kb.by_id["case-reb-11"].text and "연 8%" in kb.by_id["case-reb-11"].text
        assert "370,000,000원" in kb.by_id["case-reb-05"].text and "[신청인 의견 — 임대인]" in kb.by_id["case-reb-08"].text
    # 사례는 규칙 엔진 설명(R1~R10)의 근거로 쓰지 않는다
    linked = {i for ids in kb.rule_links.values() for i in ids}
    assert not linked & {c.id for c in cases + summaries}
