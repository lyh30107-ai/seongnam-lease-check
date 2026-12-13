"""Independent, synthetic rank tables. No private PDF, personal data or scoring files."""
import pytest

from app.core.lookups import LookupError
from app.core.registry_rows import extract_registry


def word(page, y, x, text, width=.07):
    return {"쪽": page, "텍스트": text, "왼쪽": x, "오른쪽": x+width, "위": y, "아래": y+.012}


def table(page, section, entries, *, summary=False, unit=401):
    rows = [word(page,.04,.2,"주요 등기사항 요약" if summary else "등기사항전부증명서"),
            word(page,.10,.1,f"[집합건물] 가상시 예시동 1 예시 제22동 제4층 제{unit}호",.70),
            word(page,.20,.1,{"갑구":"소유지분을 제외한 소유권에 관한 사항",
                               "을구":"소유권 이외의 권리에 관한 사항"}[section],.40),
            word(page,.25,.06,"순위번호"), word(page,.25,.18,"등기목적"), word(page,.25,.45,"접수정보")]
    for i,(rank, purpose, amount) in enumerate(entries):
        y=.31+i*.08
        rows.extend([word(page,y,.08,rank,.025),word(page,y,.16,purpose,.22)])
        if amount:
            rows.append(word(page,y+.022,.68,f"채권최고액 금{amount:,}원",.20))
    return rows


def parse(*pages):
    return extract_registry([w for p in pages for w in p], "unrelated-filename.pdf", "this-document", "test")


def labels(doc):
    return [f["label"] for f in doc["registry_facts"]]


def test_cancellation_and_active_entry_have_independent_scoped_citations():
    body=table(1,"갑구",[("7","가처분",None),("9","압류",None),("12","7번가처분등기말소",None)])
    summary=table(2,"갑구",[("9","압류",None)],summary=True)
    doc=parse(body,summary)
    assert doc["unit"] == "22동 401호"
    assert "갑구 12번 → 7번 가처분 말소" in labels(doc)
    active = next(f for f in doc["registry_facts"] if "9번 압류 · 발급본에 존속" in f["label"])
    cited=[next(e for e in doc["evidence"] if e["evidence_id"]==ref) for ref in active["evidence_ids"]]
    assert [e["page"] for e in cited] == [1,2]
    assert all(e["doc_version_hash"] == "this-document" and len(e["bbox"]) == 4 for e in cited)


def test_cross_section_and_missing_target_do_not_link():
    doc=parse(table(1,"갑구",[("2","가처분",None)]),
              table(2,"을구",[("6","2번가처분등기말소",None)]))
    assert doc["warnings"] and not any("→" in s for s in labels(doc))
    assert not any("기록사항 없음" in s for s in labels(doc))


def test_conflicting_active_summary_withholds_both_conclusions():
    doc=parse(table(1,"갑구",[("2","가처분",None),("6","2번가처분등기말소",None)]),
              table(2,"갑구",[("2","가처분",None)],summary=True))
    assert doc["warnings"]
    assert not any("발급본에 존속" in s or "→" in s for s in labels(doc))


def test_mortgage_amount_belongs_to_its_own_rank():
    doc=parse(table(1,"을구",[("2","근저당권설정",19000000),("4","근저당권설정",85000000),
                            ("7","2번근저당권설정등기말소",None)]),
              table(2,"을구",[("4","근저당권설정",None)],summary=True))
    assert "을구 7번 → 2번 근저당권 말소" in labels(doc)
    assert "을구 4번 근저당권 · 발급본에 존속 · 채권최고액 85,000,000원" in labels(doc)
    assert not any("19,000,000원" in s for s in labels(doc))


def test_mixed_units_are_rejected_even_when_ranks_match():
    with pytest.raises(LookupError,match="동·호"):
        parse(table(1,"갑구",[("5","압류",None)]),
              table(2,"갑구",[("5","압류",None)],summary=True,unit=402))


def test_no_earlier_cancellation_does_not_prove_an_active_seizure():
    doc = parse(table(1, "갑구", [("3", "압류", None)]))
    assert "갑구 3번 압류 · 존속 여부 확인 필요" in labels(doc)
    assert not any("기재 없음" in label for label in labels(doc))


def test_empty_section_requires_explicit_original_row():
    page = table(1, "을구", [])[:3] + [word(1, .3, .45, "기록사항 없음")]
    doc = parse(page)
    assert "을구 기록사항 없음 · 채권최고액 기재 없음" in labels(doc)
    assert len(doc["registry_facts"][-1]["evidence_ids"]) == 1


def test_synthetic_pdf_reuses_only_its_versioned_registry_evidence():
    import hashlib
    from app.core.registry_sample import SAMPLE_REGISTRY, read_registry_document

    data = SAMPLE_REGISTRY.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    doc = read_registry_document(data, "renamed.pdf")
    assert doc["saved_response"] and doc["unit"] == "103동 801호"
    assert doc["filename"] == "renamed.pdf" and doc["doc_version_hash"] == digest
    assert all(e["doc_version_hash"] == digest for e in doc["evidence"])
    assert [len(f["evidence_ids"]) for f in doc["registry_facts"]] == [2, 1]
    with pytest.raises(LookupError):
        read_registry_document(b"not a PDF", SAMPLE_REGISTRY.name)


def test_heading_reread_requires_same_address_and_unit_on_every_page():
    first = table(1, "갑구", [])
    second = table(2, "갑구", [])
    heading = first[1]["텍스트"]
    second[1]["텍스트"] = heading.replace("제4층", "As")
    result = extract_registry(first + second, "scan.pdf", "digest", "ocr", {(2, 2): heading})
    assert result["unit"] == "22동 401호"
    with pytest.raises(LookupError):
        extract_registry(first + second, "scan.pdf", "digest", "ocr", {(2, 2): heading.replace("예시동 1", "예시동 2")})
    second[1]["텍스트"] = heading.replace("401호", "402호")
    with pytest.raises(LookupError):
        extract_registry(first + second, "scan.pdf", "digest", "ocr", {(2, 2): heading})


def test_split_korean_column_names_keep_cancellation_scoped_to_rank():
    body = table(1, "갑구", [("4", "가처분", None), ("6", "4번가처분등기말소", None)])
    body[3:5] = [word(1, .25, x, text, .02) for x, text in
                 ((.04, "순"), (.07, "위"), (.10, "번호"), (.16, "등"), (.19, "기"), (.22, "목적"))]
    doc = parse(body)
    assert "갑구 6번 → 4번 가처분 말소" in labels(doc)
