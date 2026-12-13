import hashlib
import json

import pytest

from app.core.agent.attachments import attachment_from_lines, attachment_from_tokens, check_input_from_attachment
from app.core.lookups import LookupError, read_saved_tokens


def text_attachment(lines):
    return attachment_from_lines(b"%PDF-test", "임대차.pdf", lines)


def test_tokens_retain_value_box_source_and_page_line_after_sort():
    def token(word, left, right, top):
        return dict(text=word, confidence=0.99, bbox_norm=[left, top, right, top + 0.04])
    tokens = [
        token("서판교로", 0.4, 0.6, 0.2), token("소재지", 0.05, 0.15, 0.2),
        token("29", 0.65, 0.7, 0.2), token("임대차계약서", 0.2, 0.7, 0.05),
        token("단지명", 0.05, 0.15, 0.3), token("판교원마을", 0.4, 0.7, 0.3),
        token("조회할 동", 0.05, 0.15, 0.4), token("918동", 0.4, 0.7, 0.4),
    ]
    data = json.dumps({"pages": [{"page": 2, "tokens": tokens}]}).encode()
    attachment = attachment_from_tokens(data, "문서_tokens.json")
    assert attachment["doc_version_hash"] == hashlib.sha256(data).hexdigest()
    assert attachment["saved_response"] and attachment["warnings"] == []
    fields = {e["field"]: e for e in attachment["evidence"]}
    road = fields["contract.address.road"]
    assert (road["value"], road["page"], road["line"]) == ("서판교로 29", 2, 2)
    assert road["bbox"] == pytest.approx([0.4, 0.2, 0.7, 0.24])
    assert road["bbox_unit"] == "정규화"
    assert len({e["evidence_id"] for e in fields.values()}) == 3
    inp = check_input_from_attachment(attachment)
    assert inp.contract.address.road == road["value"] and inp.contract.address.dong == "918동"
    assert (inp.contract.deposit, inp.registry, inp.ledger) == (None, None, None)
    assert inp.contract.terms_section_reviewed is False


def test_wrapped_address_and_joined_unit_numbers_from_property_section_only():
    attachment = text_attachment([
        (1, "주택 임대차계약서"), (1, "소재지 경기도 성남시 분당구"),
        (1, "서판교로 29, 918동1201호"), (1, "임차인 주소"), (1, "소재지 다른로 18"),
    ])
    evidence = attachment["evidence"]
    assert [(ev["value"], ev["line"], ev["end_line"]) for ev in evidence] == [
        ("경기도 성남시 분당구 서판교로 29", 2, 3), ("918동", 3, 3), ("1201호", 3, 3)]
    assert all(ev["bbox"] is None for ev in evidence)
    assert check_input_from_attachment(attachment).contract.address.ho == "1201호"


def test_unrelated_document_or_unlabelled_address_creates_no_contract():
    for lines in [
        [(1, "등기사항전부증명서"), (1, "부동산의 표시"), (1, "소재지 서판교로 29")],
        [(1, "임대차계약서"), (1, "임대인 주소 서판교로 29"), (1, "임차인 주소 예시로 7")],
        [(1, "임대차계약서"), (1, "소재지"), (2, "서판교로 29")],
    ]:
        result = text_attachment(lines)
        assert not result["evidence"] and result["warnings"]
        assert check_input_from_attachment(result).contract is None


def test_conflicting_properties_hold_all_rule_address_fields():
    attachment = text_attachment([(1, "임대차 목적물 표시"), (1, "소재지 서판교로 29"), (1, "조회할 동 918동"),
                                  (1, "소재지 서판교로 21")])
    assert all(e["status"] == "conflict" for e in attachment["evidence"])
    assert check_input_from_attachment(attachment).contract is None


def test_no_composite_address_from_different_pages():
    doc = [(1, "임대차 목적물 표시"), (1, "소재지 서판교로 29"), (2, "임대차 목적물 표시"), (2, "조회할 동 918동")]
    partial = text_attachment(doc)
    assert check_input_from_attachment(partial).contract.address.dong is None
    assert partial["evidence"][-1]["status"] == "unlinked"
    ambiguous = text_attachment(doc + [(2, "소재지 경기도 성남시 분당구 판교동 585")])
    assert check_input_from_attachment(ambiguous).contract is None


@pytest.mark.parametrize("name", ["gold.json", "검증결과.json", "평가_결과.pdf", "Q01_labels.json", "정답지.pdf"])
def test_grading_artifacts_are_never_evidence(name):
    with pytest.raises(LookupError, match="문의 근거"):
        attachment_from_tokens(b"{}", name)
    with pytest.raises(LookupError, match="문의 근거"):
        attachment_from_lines(b"test", name, [])


def test_lookup_and_upload_share_normalized_bbox_validation():
    raw = json.dumps({"pages": [{"page": 1, "tokens": [
        {"text": "서판교로", "confidence": 0.9, "bbox_norm": [-0.1, 0, 0.2, 1]}]}]}).encode()
    for call in (lambda: read_saved_tokens(raw), lambda: attachment_from_tokens(raw, "saved.json")):
        with pytest.raises(LookupError, match="좌표"):
            call()
