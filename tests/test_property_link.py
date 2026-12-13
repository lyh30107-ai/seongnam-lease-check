"""실제 보관한 표제부 행·부분 등기부의 근거를 티켓 버전에 묶어 검사한다."""
import json
from copy import deepcopy

import pytest

from app.core.agent import Inquiry, Store, handle
from app.core.agent.attachments import attachment_from_lines, attachment_from_tokens
from app.core.agent.property_review import SAMPLES, comparison
from app.core.agent.property_sources import (attached_documents, ledger_result_document, pangyo_ledger,
                                             registry_from_tokens, with_supplement)
from app.core.agent.review_checks import review_token
from app.core.lookups import LookupError, pdf_address_lines


def contract():
    data = (SAMPLES / "pangyo-sample.pdf").read_bytes()
    return attachment_from_lines(data, "판교원마을_소재지_견본.pdf", pdf_address_lines(data))


def registry_sample(road="경기도 성남시 분당구 서판교로 29", dong="918동"):
    lines = ["등기사항전부증명서", "【 표 제 부 】", f"도로명주소 {road}", f"동명칭 {dong}",
             "【 갑 구 】", "도로명주소 소유자의주소로 99"]
    rows = [{"text": text, "confidence": .98, "bbox_norm": [.1, n*.1, .8, n*.1+.06]}
            for n, text in enumerate(lines)]
    return json.dumps({"pages": [{"page": 1, "tokens": rows}]}, ensure_ascii=False).encode()


@pytest.mark.parametrize("source", ["pdf", "saved_ocr"])
def test_stored_ledger_ticket_and_evidence(source):
    tokens = SAMPLES / "pangyo-tokens.json"
    a = contract() if source == "pdf" else attachment_from_tokens(tokens.read_bytes(), tokens.name)
    old = handle(Inquiry("계약을 점검해 주세요", attachment=a), use_model=False)
    store = Store()
    store.save(old)
    bundle = with_supplement(a, pangyo_ledger())
    assert "supplements" not in a
    result = handle(Inquiry(old.text, attachment=bundle), use_model=False)
    result = store.supplement(old.id, result, expected_version=review_token(old))
    assert store.get(old.id).attachment == bundle
    assert review_token(old) != review_token(result)
    results = {f["rule"]: f for f in result.findings}
    assert [key for key, f in results.items() if f["status"] == "이상 없음"] == ["R2", "R5"]
    assert results["R2"]["missing"] == ["등기부"]
    assert results["R5"]["values"]["main_use"] == "공동주택"
    assert "위반건축물 표시 여부는 확인하지 못했습니다." in results["R5"]["details"]
    evidence = {e["evidence_id"]: e for d in [bundle, *bundle["supplements"]] for e in d["evidence"]}
    fields = {evidence[k]["field"] for k in results["R2"]["evidence_ids"]}
    assert fields == {"contract.address.road", "contract.address.dong", "ledger.address.road", "ledger.address.lot", "ledger.address.dong"}
    [use] = (evidence[k] for k in results["R5"]["evidence_ids"])
    assert (use["field"], use["page"], use["line"], use["bbox_unit"]) == ("ledger.main_use", 1, 1, "픽셀")
    assert "등기부" not in attached_documents(bundle)
    assert {r["항목"] for r in comparison(attached_documents(bundle)) if r["대조 결과"] == "일치"} == {"건물명", "도로명주소", "동"}


def test_registry_title_supplies_only_location():
    registry = registry_from_tokens(registry_sample(), "등기부_tokens.json")
    bundle = with_supplement(with_supplement(contract(), pangyo_ledger()), registry)
    results = {f["rule"]: f for f in handle(Inquiry("계약을 점검해 주세요", attachment=bundle), use_model=False).findings}
    assert set(results["R2"]["values"]) == {"계약서", "건축물대장", "등기부"}
    assert results["R2"]["values"]["등기부"]["dong"] == "918동"
    assert results["R2"]["missing"] == []
    assert results["R4"]["status"] == "확인 불가"
    assert {e["page"] for e in registry["evidence"]} == {1}
    assert all("소유자" not in e["value"] for e in registry["evidence"])


def test_wrong_property_and_grading_sources_cannot_enter_ticket():
    a = contract()
    for r in [registry_sample("경기도 성남시 분당구 다른길 1"), registry_sample(dong="919동"),
              registry_sample(dong="확인 불가")]:
        with pytest.raises(ValueError):
            with_supplement(a, registry_from_tokens(r, "판독.json"))
    with pytest.raises(LookupError):
        registry_from_tokens(registry_sample(), "gold.json")
    other = deepcopy(pangyo_ledger())
    other["doc_version_hash"] = "1" * 64
    with pytest.raises(ValueError, match="다른 버전"):
        with_supplement(with_supplement(a, pangyo_ledger()), other)
    assert with_supplement(with_supplement(a, pangyo_ledger()), pangyo_ledger()) == with_supplement(a, pangyo_ledger())


def test_received_ledger_response_has_its_own_row_version():
    row = {"건물명": "판교원마을", "동": "918", "도로명주소": "경기도 성남시 분당구 서판교로 29", "주용도": "공동주택"}
    doc = ledger_result_document([row], 2, 0)
    assert all(e["page"] == 2 and e["line"] == 1 and e["bbox"] is None for e in doc["evidence"])
    assert attached_documents(with_supplement(contract(), doc))["건축물대장"]["동"] == "918동"
