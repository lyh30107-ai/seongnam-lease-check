"""Compare fields within one saved document bundle."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from app.core.lookups import document_addresses, document_buildings, pdf_address_lines
from app.core.rules.r2_address import _norm, _unit

DOCS = ("계약서", "등기부", "건축물대장")
FIELDS = ("도로명주소", "지번주소", "건물명", "동", "호", "임대인·소유자", "주용도")
APP = Path(__file__).resolve().parents[2]
SAMPLES = APP / "data/property_samples"


def from_structured(payload):
    """The standard CheckInput JSON already separates the three documents."""
    result = {}
    if not isinstance(payload, dict) or not any(payload.get(k) for k in ("contract", "registry", "ledger")):
        raise ValueError("contract, registry, ledger 중 한 개 이상의 문서가 필요합니다.")
    for key, title in zip(("contract", "registry", "ledger"), DOCS):
        record = payload.get(key)
        if record is None:
            continue
        if not isinstance(record, dict):
            raise ValueError("각 문서는 JSON 객체여야 합니다.")
        address = record.get("address") or {}
        if not isinstance(address, dict):
            raise ValueError("주소 필드 형식을 확인하세요.")
        fields = {label: address.get(k) for label, k in zip(("도로명주소", "지번주소", "동", "호"), ("road", "lot", "dong", "ho"))}
        fields.update(건물명=record.get("building_name"), 주용도=record.get("main_use"))
        people = record.get("landlords", []) if key == "contract" else []
        if key == "registry":
            owners = record.get("owners", [])
            if not isinstance(owners, list) or not all(isinstance(o, dict) for o in owners):
                raise ValueError("소유자 목록의 형식을 확인하세요.")
            people = [o.get("name") for o in owners]
        if not isinstance(people, list) or not all(isinstance(p, str) and p.strip() for p in people):
            raise ValueError("기명자 이름 형식을 확인하세요.")
        if not all(v is None or isinstance(v, str) for v in fields.values()):
            raise ValueError("주소·동·호·건물명·용도는 문자열로 입력하세요.")
        fields["임대인·소유자"] = " / ".join(sorted(set(people)))
        result[title] = fields
    return result


def pangyo():
    manifest = json.loads((SAMPLES / "pangyo.json").read_text())
    pdf = (SAMPLES / "pangyo-sample.pdf").read_bytes()
    capture = (SAMPLES / "pangyo-ledger.jpg").read_bytes()
    if (hashlib.sha256(pdf).hexdigest() != manifest["contract_sha256"]
            or hashlib.sha256(capture).hexdigest() != manifest["capture_sha256"]):
        raise ValueError("견본 또는 표제부 캡처의 버전이 변경됐습니다.")
    lines = list(pdf_address_lines(pdf))
    [(page, road)] = document_addresses(lines)
    [(dong_page, dong)] = document_buildings(lines)
    [building] = [line.split(maxsplit=1)[1] for n, line in lines if n == page and line.startswith("단지명 ")]
    if dong_page != page:
        raise ValueError("동과 주소의 원문 위치를 확인하세요.")
    from app.core.agent.property_sources import pangyo_ledger, document_fields
    return {"계약서": {"도로명주소": road, "건물명": building, "동": dong + "동"},
            "건축물대장": document_fields(pangyo_ledger())}


def ticket_documents(case):
    result = {}
    for r in case["evidence"]:
        title = {"contract": "계약서", "registry": "등기부"}[r["document"]]
        fields = result.setdefault(title, {})
        if r["field"] == "lessor_name" and r["status"] == "confirmed":
            fields["임대인·소유자"] = r["normalized_value"]
    return result


def comparison(documents):
    rows = []
    for field in FIELDS:
        values = {doc: (documents.get(doc, {}).get(field) or "").strip() for doc in DOCS}
        present = [v for v in values.values() if v]
        if not present:
            continue
        if field in ("도로명주소", "지번주소"):
            normalized = [_norm(v) for v in present]
        elif field in ("동", "호"):
            # Preserve alphabetic or Korean building designators as well as numbers.
            normalized = [_unit(v, field) if re.fullmatch(r"(?:제\s*)?(?:\d+층\s*제?)?[A-Za-z]*\d+\s*[동호]?", v)
                          else re.sub(r"\s", "", v).removeprefix("제").removesuffix(field) for v in present]
        else:
            normalized = ["".join(v.split()) for v in present]
        status = "단일 출처" if len(normalized) == 1 else ("일치" if len(set(normalized)) == 1 else "불일치")
        rows.append({"항목": field, **{d: v or "—" for d, v in values.items()}, "대조 결과": status})
    return rows
