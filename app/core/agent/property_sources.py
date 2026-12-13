"""티켓의 계약서 버전에 표제부 판독 근거를 연결한다."""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy

from app.core.agent.attachments import _DONG, _HO, _filename
from app.core.agent.property_review import SAMPLES
from app.core.lookups import LookupError, document_addresses, ocr_word_lines, read_saved_tokens
from app.core.rules.r2_address import _norm, _unit


FIELD_LABELS = {"address.road": "도로명주소", "address.lot": "지번주소", "address.dong": "동",
                "address.ho": "호", "building_name": "건물명", "main_use": "주용도"}
KIND_NAMES = {"ledger": "건축물대장", "registry": "등기부"}


def evidence(kind, field, text, digest, page, line, bbox=None, unit=None):
    field = f"{kind}.{field}"
    value = text + "동" if field.endswith(".dong") and text.isdecimal() else text
    return {"evidence_id": f"{digest}:p{page}:l{line}:{field}", "field": field, "value": value,
            "raw_text": text, "page": page, "line": line, "end_line": line, "bbox": bbox,
            "bbox_unit": unit, "status": "read"}


def pangyo_ledger():
    spec = json.loads((SAMPLES / "pangyo.json").read_text(encoding="utf-8"))["ledger_table"]
    data = (SAMPLES / spec["filename"]).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != spec["sha256"]:
        raise ValueError("보관한 918동 표제부 조회 화면의 버전을 확인하세요.")
    return {"kind": "ledger", "filename": spec["filename"], "doc_version_hash": digest,
            "source": "건축HUB 저장 조회 화면 · 918동 행 수동 전사", "saved_response": True,
            "evidence": [evidence("ledger", key, raw, digest, spec["page"], spec["data_row"], box, "픽셀")
                         for key, (raw, box) in spec["cells"].items()]}


def contract_fields(attachment):
    fields = document_fields(attachment)
    names = {e["value"] for e in attachment["evidence"]
             if e["field"] == "document.complex_name" and e["status"] == "read"}
    if len(names) == 1:
        fields["건물명"] = names.pop()
    return fields


def document_fields(doc):
    fields = {}
    for ev in doc["evidence"]:
        field = ev["field"].partition(".")[2]
        if ev["status"] == "read" and field in FIELD_LABELS:
            fields[FIELD_LABELS[field]] = ev["value"]
    return fields


def attached_documents(attachment):
    docs = {"계약서": contract_fields(attachment)}
    for extra in attachment.get("supplements", []):
        docs[KIND_NAMES[extra["kind"]]] = document_fields(extra)
    return docs


def _base(value):
    return _norm(value).removesuffix("번지")


def validate_subject(attachment, document):
    """서로 대조 가능한 소재지로 같은 물건인지 확인하고, 동·호가 있으면 함께 확인한다."""
    known = list(attached_documents(attachment).values())
    new = document_fields(document)
    if not any(new.get(k) and row.get(k) and _base(new[k]) == _base(row[k])
               for row in known for k in ("도로명주소", "지번주소")):
        raise ValueError("계약서 또는 연결된 서류와 같은 도로명주소·지번을 확인할 수 없습니다.")
    if any(row.get("동") for row in known) and not new.get("동"):
        raise ValueError("같은 필지의 다른 동과 구분하려면 보완 서류에 동 표기가 필요합니다.")
    if document["kind"] == "registry" and any(row.get("호") for row in known) and not new.get("호"):
        raise ValueError("해당 전유부분을 확인하려면 등기부 표제부에 호수 표기가 필요합니다.")
    for row in known:
        for key in ("동", "호"):
            if row.get(key) and new.get(key) and _unit(row[key], key) != _unit(new[key], key):
                raise ValueError(f"기존 서류와 보완 서류의 {key} 표기가 달라 연결을 보류했습니다.")
    if new.get("동") and not any(row.get("동") for row in known):
        raise ValueError("제출 서류에서 해당 동을 특정할 수 없습니다.")


def with_supplement(attachment, document):
    validate_subject(attachment, document)
    linked = deepcopy(attachment)
    docs = linked.setdefault("supplements", [])
    for old in docs:
        if old["kind"] == document["kind"]:
            if old["doc_version_hash"] == document["doc_version_hash"]:
                return linked
            raise ValueError(f"이 티켓에 다른 버전의 {KIND_NAMES[old['kind']]}가 이미 연결되어 있습니다.")
    doc = deepcopy(document)
    doc["parent_doc_version_hash"] = attachment["doc_version_hash"]
    docs.append(doc)
    return linked


def address_evidence_ids(attachment, rule, values):
    docs = [(attachment, "contract", "계약서")]
    docs.extend((d, d["kind"], KIND_NAMES[d["kind"]]) for d in attachment.get("supplements", []))
    found = []
    for doc, kind, title in docs:
        for item in doc["evidence"]:
            field = item["field"]
            if item["status"] != "read":
                continue
            if rule == "R2" and field.startswith(kind + ".address."):
                value = values.get(title, {}).get(field.rsplit(".", 1)[1])
            elif rule == "R5" and field == "ledger.main_use":
                value = values.get("main_use")
            else:
                continue
            if value == item["value"]:
                found.append(item["evidence_id"])
    return found


def ledger_result_document(rows, page, index):
    """이미 조회된 페이지를 문서로 보관한다. digest는 정규화한 페이지 데이터의 버전이다."""
    content = json.dumps({"page": page, "rows": rows}, ensure_ascii=False, sort_keys=True).encode()
    digest = hashlib.sha256(content).hexdigest()
    row = rows[index]
    items = []
    for key, label in FIELD_LABELS.items():
        value = row.get(label)
        if isinstance(value, str) and value.strip():
            items.append(evidence("ledger", key, value.strip(), digest, page, index + 1))
    return {"kind": "ledger", "filename": f"건축HUB_표제부_{page}쪽_{index + 1}행.json",
            "source": "건축HUB 응답 · 선택한 표제부 행", "saved_response": True,
            "doc_version_hash": digest, "evidence": items}


# 표제부 안에 명시된 필드만 가져온다. 갑구·을구 문구나 권리자 주소는 사용하지 않는다.
_REGISTRY_TITLE = re.compile(r"등기사항(?:전부|일부)증명서|등기부등본")
_SECTIONS = re.compile(r"^[\s【\[(]*(표\s*제\s*부|갑\s*구|을\s*구)")
_LABELS = re.compile(r"^(?:\[([^\]]+)\]|(도로명\s*주소|지번\s*주소|소재지|동\s*명칭|동|호수))\s*[:：]?\s*(.+)$")


def registry_from_tokens(data, filename):
    name = _filename(data, filename)
    if len(data) > 2_000_000:
        raise LookupError("등기부 판독 파일은 2 MB 이하여야 합니다.")
    digest = hashlib.sha256(data).hexdigest()
    lines = [(page, tokens, " ".join(t["텍스트"] for t in tokens)) for page, tokens in ocr_word_lines(read_saved_tokens(data))]
    if not any(_REGISTRY_TITLE.search(text.replace(" ", "")) for _, _, text in lines):
        raise LookupError("등기사항증명서 제목을 확인할 수 없습니다.")
    items = []
    last_page = None
    in_title = False
    for page, tokens, text in lines:
        if page != last_page:
            last_page, number, in_title = page, 0, False
        number += 1
        section = _SECTIONS.match(text)
        if section:
            in_title = section[1].replace(" ", "") == "표제부"
            continue
        m = _LABELS.match(text)
        if not in_title or not m:
            continue
        label, value = (m[1] or m[2]).replace(" ", ""), m[3].strip()
        parsed = []
        if label in ("도로명주소", "지번주소", "소재지"):
            found = document_addresses([(page, value)])
            if len(found) > 1:
                raise LookupError("소재지 후보가 여러 개인 등기부는 물건을 특정한 뒤 연결하세요.")
            if not found:
                continue
            address = found[0][1]
            key = "address.road" if re.search(r"(?:로|길)\s*\d+(?:-\d+)?$", address) else "address.lot"
            parsed.append((key, address))
            for field, pattern in (("address.dong", _DONG), ("address.ho", _HO)):
                parsed.extend((field, found_unit.group()) for found_unit in pattern.finditer(value))
        elif label in ("동", "동명칭") and re.fullmatch(r"(?:제\s*)?\d+\s*동", value):
            parsed.append(("address.dong", value))
        elif label == "호수" and re.fullmatch(r"(?:제\s*)?\d+\s*호", value):
            parsed.append(("address.ho", value))
        else:
            continue
        box = [min(t["왼쪽"] for t in tokens), min(t["위"] for t in tokens),
               max(t["오른쪽"] for t in tokens), max(t["아래"] for t in tokens)]
        for field, raw in parsed:
            items.append(evidence("registry", field, raw, digest, page, number, box, "정규화 · 원문 행"))
    addresses = [e for e in items if e["field"] in ("registry.address.road", "registry.address.lot")]
    if not addresses:
        raise LookupError("등기부 표제부에서 명시된 소재지 행을 찾지 못했습니다.")
    if len({i["page"] for i in items}) != 1 or any(len({i["value"] for i in items if i["field"] == key}) > 1
                                                   for key in {i["field"] for i in items}):
        raise LookupError("등기부의 목적물 후보가 여럿이어서 연결을 보류했습니다.")
    return {"kind": "registry", "filename": name, "source": "등기부 표제부 · 저장된 OCR",
            "saved_response": True, "doc_version_hash": digest, "evidence": items}
