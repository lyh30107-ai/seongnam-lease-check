"""규칙 엔진(R1~R10)과 결과 설명 검증. 실행: pytest tests/test_rules.py"""
import copy
import json
from datetime import date
from pathlib import Path

import pytest

from app.core.rag.answer import BANNED
from app.core.rag.explain import explain
from app.core.rag.index import get_kb
from app.core.rules import (r1_owner, r2_address, r3_senior, r4_restrictions, r5_residential, r6_broker,
                            r7_small_deposit, r8_guarantee, r9_listing, r10_terms)
from app.core.rules.engine import RULES, by_priority, run_checks
from app.core.rules.models import (Address, BrokerLookup, BuildingLedger, CheckInput, Contract, Listing, Owner,
                                   Registry, RegistryEntry)
from app.core.rules.reading import housing_type
from app.core.rules.result import TITLES, Status, won

SAMPLE = json.loads((Path(__file__).parent / "fixtures" / "sample_case.json").read_text(encoding="utf-8"))
SAMPLE.pop("_comment")


def sample(**changes) -> CheckInput:
    """가상 사례를 읽어 일부 값만 바꾼다. 예: sample(market_price=None)"""
    inp = CheckInput.from_dict(copy.deepcopy(SAMPLE))
    for key, value in changes.items():
        setattr(inp, key, value)
    return inp


def entry(section, kind, amount=None, received="2021-06-10", cancelled=False):
    return RegistryEntry(section, kind, date.fromisoformat(received) if received else None, amount, cancelled=cancelled)


# ---- 전체 흐름 ----

def test_sample_case_statuses():
    statuses = {f.rule_id: f.status for f in run_checks(sample())}
    assert statuses == {
        "R1": Status.OK, "R2": Status.OK, "R3": Status.CHECK, "R4": Status.OK, "R5": Status.OK,
        "R6": Status.OK, "R7": Status.NOTE, "R8": Status.CHECK, "R9": Status.CHECK, "R10": Status.CHECK,
    }


def test_empty_input_is_unknown_everywhere_and_never_crashes():
    findings = run_checks(CheckInput())
    assert [f.rule_id for f in findings] == list(RULES) == list(TITLES)
    assert all(f.status is Status.UNKNOWN and f.missing for f in findings)


def test_no_verdict_words_in_any_rule_text():
    """서비스 원칙: 안전·위험을 단정하지 않는다."""
    cases = [sample(), CheckInput(), sample(market_price=1_000_000_000, official_price=900_000_000)]
    for inp in cases:
        for f in run_checks(inp):
            text = " ".join([f.summary, *f.details])
            assert not any(word in text for word in (*BANNED, "안전", "위험", "사기")), (f.rule_id, text)


def test_from_dict_rejects_unknown_keys_and_reads_dates():
    inp = sample()
    assert inp.registry.issued == date(2026, 12, 5) and inp.contract.balance_date == date(2026, 12, 28)
    assert inp.registry.entries[1].amount == 60_000_000 and inp.registry.owners[0].name == "김임대"
    broken = copy.deepcopy(SAMPLE)
    broken["contract"]["depsoit"] = 1
    with pytest.raises(ValueError, match="depsoit"):
        CheckInput.from_dict(broken)


# ---- R1 ----

def test_r1_names():
    inp = sample()
    inp.contract.landlords = ["김 임대"]
    assert r1_owner.check(inp).status is Status.OK
    inp.contract.landlords = ["이타인"]
    assert r1_owner.check(inp).status is Status.CHECK
    inp = sample()
    inp.registry.owners = [Owner("김임대", "2분의 1"), Owner("최공유", "2분의 1")]
    finding = r1_owner.check(inp)
    assert finding.status is Status.CHECK and "최공유" in finding.summary
    inp.contract.landlords = ["김임대", "최공유"]
    assert r1_owner.check(inp).status is Status.OK
    inp.contract.signed_by_agent = True
    finding = r1_owner.check(inp)
    assert finding.status is Status.NOTE and any("위임장" in d for d in finding.details)


# ---- R2 ----

def test_r2_addresses():
    assert r2_address.check(sample()).status is Status.OK
    inp = sample()
    inp.registry.address.ho = "제3층 제303호"
    finding = r2_address.check(inp)
    assert finding.status is Status.CHECK and any("303" in d for d in finding.details)
    inp = sample()
    inp.ledger.address.road = "경기도 성남시 수정구 가상로 14"
    assert r2_address.check(inp).status is Status.CHECK
    inp = sample()
    inp.registry.address.ho = None            # 다가구처럼 등기부에 호수가 없는 경우
    assert r2_address.check(inp).status is Status.NOTE
    inp = sample(ledger=None)
    inp.registry.address = Address(road="성남시 수정구 다른로 1")   # 계약서는 도로명+지번, 등기부는 도로명만
    assert r2_address.check(inp).status is Status.CHECK
    only_contract = sample(registry=None, ledger=None)
    assert r2_address.check(only_contract).status is Status.UNKNOWN


def test_r2_unit_normalisation():
    assert r2_address._unit("제101동", "동") == "101" and r2_address._unit("101", "동") == "101"
    assert r2_address._unit("제3층 제302호", "호") == "302" and r2_address._unit("B01호", "호") == "B1"
    assert r2_address._unit("가동", "동") == "가" and r2_address._unit(None, "호") is None


# ---- R3 ----

@pytest.mark.parametrize("market, status", [
    (350_000_000, Status.OK),       # 2.4억 / 3.5억 = 68.6%
    (342_000_000, Status.NOTE),     # 70.2%
    (300_000_000, Status.CHECK),    # 정확히 80%
    (280_000_000, Status.CHECK),    # 85.7%
])
def test_r3_thresholds(market, status):
    finding = r3_senior.check(sample(market_price=market))
    assert finding.status is status and finding.values["senior_total"] == 60_000_000


def test_r3_counts_only_live_rights_and_needs_amounts_and_price():
    inp = sample(market_price=1_000_000_000)
    inp.registry.entries += [entry("을구", "근저당권설정", 500_000_000, cancelled=True),
                             entry("을구", "1번근저당권변경", 60_000_000),
                             entry("을구", "전세권설정", 100_000_000),
                             entry("을구", "주택임차권", 50_000_000)]
    finding = r3_senior.check(inp)
    assert finding.values["senior_total"] == 210_000_000 and any("임차권등기가 있습니다" in d for d in finding.details)
    inp.registry.entries.append(entry("을구", "근저당권설정", None))
    assert r3_senior.check(inp).status is Status.UNKNOWN
    no_price = r3_senior.check(sample(market_price=None))
    assert no_price.status is Status.UNKNOWN and "6,000만원" in no_price.summary and "추정 시세(실거래가)" in no_price.missing


# ---- R4 ----

def test_r4_restrictions():
    assert r4_restrictions.check(sample()).status is Status.OK      # 말소된 압류뿐
    for kind, label in [("가압류", "가압류"), ("압류", "압류"), ("가처분", "가처분"), ("임의경매개시결정", "경매개시결정"),
                        ("신탁", "신탁"), ("소유권이전청구권가등기", "가등기")]:
        inp = sample()
        inp.registry.entries.append(entry("갑구", kind))
        finding = r4_restrictions.check(inp)
        assert finding.status is Status.CHECK and finding.values["kinds"] == [label], kind
    inp = sample()
    inp.registry.entries.append(entry("갑구", "3번가압류등기말소"))
    assert r4_restrictions.check(inp).status is Status.OK


# ---- R5 ----

@pytest.mark.parametrize("use, kind, status", [
    ("공동주택(아파트)", "apartment", Status.OK),
    ("다가구주택", "detached_multi", Status.OK),
    ("공동주택(다세대주택)", "row_multiplex", Status.OK),
    ("업무시설(오피스텔)", "officetel", Status.NOTE),
    ("제2종근린생활시설", "non_residential", Status.CHECK),
    ("제2종 근린생활시설(다중생활시설)", "non_residential", Status.CHECK),
    ("숙박시설", "non_residential", Status.CHECK),
])
def test_r5_main_use(use, kind, status):
    assert housing_type(use) == kind
    assert r5_residential.check(sample(ledger=BuildingLedger(main_use=use, violation=False))).status is status


def test_r5_violation_and_missing():
    assert r5_residential.check(sample(ledger=BuildingLedger(main_use="다세대주택", violation=True))).status is Status.CHECK
    assert r5_residential.check(sample(ledger=None)).status is Status.UNKNOWN


# ---- R6 ----

def test_r6_broker():
    assert r6_broker.check(sample()).status is Status.OK
    assert r6_broker.check(sample(broker_lookup=None)).status is Status.UNKNOWN
    assert r6_broker.check(sample(broker_lookup=BrokerLookup(found=False))).status is Status.CHECK
    other = BrokerLookup(True, "다른공인중개사사무소", "박중개", "영업중")
    assert r6_broker.check(sample(broker_lookup=other)).status is Status.CHECK
    closed = BrokerLookup(True, "가상공인중개사사무소", "박중개", "업무정지")
    assert r6_broker.check(sample(broker_lookup=closed)).status is Status.CHECK
    inp = sample()
    inp.contract.direct_deal = True
    assert r6_broker.check(inp).status is Status.NOTE


# ---- R7 ----

def test_r7_uses_the_standard_of_the_first_mortgage_date():
    inp = sample()
    inp.contract.deposit = 130_000_000          # 2021-06-10 근저당 → 1억3천만원 이하 / 4,300만원
    finding = r7_small_deposit.check(inp)
    assert finding.status is Status.NOTE and finding.values["protected"] == 43_000_000 and "안에 듭니다" in finding.summary
    inp.contract.deposit = 130_000_001
    assert "대상이 아닙니다" in r7_small_deposit.check(inp).summary
    inp.registry.entries = []                   # 담보물권 없음 → 현행 1억4,500만원 / 4,800만원
    finding = r7_small_deposit.check(inp)
    assert finding.values["tenant_max"] == 145_000_000 and finding.values["protected"] == 48_000_000
    inp.contract.deposit = 30_000_000
    assert r7_small_deposit.check(inp).values["protected"] == 30_000_000
    inp.registry.entries = [entry("을구", "근저당권설정", 10_000_000, received=None)]
    assert r7_small_deposit.check(inp).status is Status.UNKNOWN
    inp.registry.entries = [entry("을구", "근저당권설정", 10_000_000, received="1989-01-01")]
    assert r7_small_deposit.check(inp).status is Status.UNKNOWN      # 경과조치가 없어 불분명한 구간


# ---- R8 ----

def test_r8_guarantee_reference():
    finding = r8_guarantee.check(sample())
    assert finding.status is Status.CHECK and finding.values["house_price"] == 238_000_000 and finding.values["limit"] == 214_200_000
    ok = r8_guarantee.check(sample(official_price=200_000_000))      # 2.8억 × 90% = 2.52억 ≥ 2.4억
    assert ok.status is Status.NOTE and "참고용" in ok.details[-1]
    assert r8_guarantee.check(sample(official_price=None)).status is Status.UNKNOWN
    inp = sample(official_price=1_000_000_000)
    inp.registry.entries.append(entry("갑구", "가압류"))
    assert any("권리침해" in d for d in r8_guarantee.check(inp).details)
    inp = sample(official_price=100_000_000)
    inp.contract.deposit = 10_000_000
    inp.registry.entries = [entry("을구", "근저당권설정", 90_000_000)]   # 선순위 9천만원 > 1.4억의 60%(8,400만원)
    assert any("60%" in d for d in r8_guarantee.check(inp).details)


def test_r8_parameters_match_the_hug_document(kb=None):
    kb = get_kb()
    p = r8_guarantee.params()
    assert all(i in kb.by_id for i in p["sources"])
    assert p["guarantee_ratio"] == 0.90 and "‘주택가격 x 전세가율(90%)’ 이내" in kb.by_id["hug-guide-cond-1"].text
    assert p["senior_ratio_max"] == 0.60 and "선순위채권이 주택가격의 60% 이내" in kb.by_id["hug-guide-cond-1"].text
    assert p["official_price_multiplier"] == 1.40
    assert "공동주택가격의 140%" in kb.by_id["hug-guide-price-villa"].text
    assert "개별단독주택가격의 140%" in kb.by_id["hug-guide-price-house"].text
    cond2 = kb.by_id["hug-guide-cond-2"].text
    assert p["deposit_cap_capital_area"] == 700_000_000 and "수도권 7억 이하" in cond2
    assert p["conversion_rate"] == 0.065 and "6.5%" in cond2
    assert p["min_lease_months"] == 12 and "1년 이상" in cond2


# ---- R9 ----

def test_r9_listing():
    finding = r9_listing.check(sample())
    assert finding.status is Status.CHECK and finding.details[0] == "관리비: 광고 3만원 / 계약서 5만원"
    assert r9_listing.check(sample(listing=Listing(180_000_000, 0, 50_000))).status is Status.OK
    assert r9_listing.check(sample(listing=Listing(180_000_000, 0, None))).status is Status.NOTE
    assert r9_listing.check(sample(listing=Listing(170_000_000, 0, 50_000))).status is Status.CHECK
    assert r9_listing.check(sample(listing=None)).status is Status.UNKNOWN


# ---- R10 ----

def test_r10_terms_and_required_items():
    finding = r10_terms.check(sample())
    assert finding.status is Status.CHECK and len(finding.details) == 2 and "근저당권이 1건" in finding.details[0]
    inp = sample()
    inp.contract.special_terms.append("임대인은 잔금 지급일까지 을구 1번 근저당권을 말소하기로 한다.")
    assert r10_terms.check(inp).status is Status.OK
    inp.contract.balance_date = None
    inp.contract.maintenance_fee = None
    finding = r10_terms.check(inp)
    assert finding.status is Status.CHECK and "잔금" in finding.details[0] and "관리비" in finding.details[1]
    inp.contract.maintenance_fee_noted = True
    assert len([d for d in r10_terms.check(inp).details if "적혀 있지 않습니다" in d]) == 1
    inp = sample()
    inp.contract.special_terms = []
    assert sum("찾지 못했습니다" in d for d in r10_terms.check(inp).details) == 2
    inp.contract.special_terms = None
    assert r10_terms.check(inp).status is Status.UNKNOWN
    no_mortgage = sample()
    no_mortgage.registry.entries = []
    assert r10_terms.check(no_mortgage).status is Status.OK


def test_r10_recognises_the_standard_contract_special_term():
    """표준계약서 특약 문장(조각 contract-term-1)을 '담보권 설정 금지 특약'으로 알아보는지."""
    text = get_kb().by_id["contract-term-1"].text
    assert r10_terms.has_no_new_security_term([text])
    assert not r10_terms.has_no_new_security_term(["임대인은 근저당권을 설정할 수 있다.", "반려동물 금지"])
    assert r10_terms.has_mortgage_removal_term(["잔금과 동시에 대출금을 상환하고 말소한다"])
    assert not r10_terms.has_mortgage_removal_term(["현 상태의 근저당권을 유지한다"])


# ---- 설명(F5) ----

def test_report_orders_by_status_and_attaches_evidence_terms_and_blind_spots():
    inp = sample()
    report = explain(run_checks(inp), inp)
    assert [e.finding.rule_id for e in report.items][:4] == ["R3", "R8", "R9", "R10"]
    assert report.counts == {"확인 필요": 4, "확인 불가": 0, "참고": 1, "이상 없음": 5}
    assert all(e.evidence for e in report.items)
    r3 = next(e for e in report.items if e.finding.rule_id == "R3")
    assert "geunjeodang" in {t.key for t in r3.terms}
    r5 = next(e for e in report.items if e.finding.rule_id == "R5")
    assert "hug-guide-price-villa" in {c.id for c in r5.evidence}          # 주택 유형(연립·다세대) 조각이 붙는다
    assert {s.key for s in report.blind_spots} == {"landlord_tax_arrears", "stale_registry_copy"}
    assert "5일 전" in next(s.message for s in report.blind_spots if s.key == "stale_registry_copy")
    markdown = report.to_markdown()
    assert "[확인 필요] R3 선순위 채권 비율" in markdown and "법률 자문이 아닙니다" in markdown


def test_multi_household_blind_spot_and_empty_report():
    inp = sample(ledger=BuildingLedger(main_use="다가구주택", violation=False))
    report = explain(run_checks(inp), inp)
    assert "multi_household_deposits" in {s.key for s in report.blind_spots}
    assert any("다른 세입자" in d for e in report.items if e.finding.rule_id == "R3" for d in e.finding.details)
    empty = CheckInput()
    assert explain(run_checks(empty), empty).counts["확인 불가"] == 10


def test_won_and_priority_order():
    assert won(145_000_000) == "1억 4,500만원" and won(48_000_000) == "4,800만원" and won(50_000) == "5만원"
    assert won(1_234_567) == "1,234,567원" and won(0) == "0원" and won(300_000_000) == "3억원"
    findings = run_checks(sample())
    assert [f.status for f in by_priority(findings)] == sorted((f.status for f in findings),
                                                               key=[Status.CHECK, Status.UNKNOWN, Status.NOTE, Status.OK].index)
