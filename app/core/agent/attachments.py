"""티켓에 첨부한 임대차 목적물 표시의 판독값과 원문 위치를 함께 보관한다."""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from app.core.lookups import (
    MAX_OCR_BYTES, LookupError, document_addresses, ocr_word_lines, read_saved_tokens,
)
from app.core.rules.models import Address, BuildingLedger, CheckInput, Contract
from app.core.registry_rows import extract_registry


_PURPOSE = re.compile(r"^(?:(?:주택|상가건물|부동산|표준|아파트)\s*)?임대차\s*(?:목적물|(?:표준\s*)?계약서)|^임대할\s*주택의\s*표시")
_OTHER_SECTION = re.compile(r"^(?:등기사항(?:전부|일부)증명서|(?:집합|일반)?건축물대장(?:$|\s*[(（])|(?:특약 및 )?계약 당사자|(?:임대인|임차인|중개사무소)(?:\s|$))")
_LABEL = re.compile(
    r"^(?P<label>(?:목적물\s*)?소재지|도로명\s*주소|지번\s*주소|단지명|조회할\s*동|"
    r"건물명\s*및\s*동\s*[·ㆍ/]\s*호|동\s*[·ㆍ/]\s*호(?:수)?|동|호수)"
    r"(?:\s*[:：]\s*|\s+|$)"
)
_DONG = re.compile(r"(?<![\w])(?:제\s*)?(\d{1,4})\s*동(?=\s|[,.)/]|$|\d{1,4}\s*호)")
_HO = re.compile(r"(?:(?<![\w])|(?<=동))(?:제\s*)?(\d{1,4})\s*호(?=\s|[,.)/]|$)")
_BLOCKED_NAME = re.compile(
    r"정답|채점|라벨|(?:평가|검증)[\s_-]*결과|(?:^|[\W_])(?:gold|labels?|scores?|grading|eval(?:uation)?|ground[_-]?truth)(?=$|[\W_])",
    re.IGNORECASE,
)


@dataclass
class _Line:
    page: int
    number: int
    text: str
    words: list[tuple[int, int, dict]]


def _filename(data: bytes, filename: str) -> str:
    name = Path(filename.replace("\\", "/")).name
    if _BLOCKED_NAME.search(name):
        raise LookupError("정답·채점·평가 파일은 문의 근거로 사용할 수 없습니다.")
    if not data or len(data) > MAX_OCR_BYTES:
        raise LookupError("내용이 있는 50 MB 이하의 파일을 선택해 주세요.")
    return name


def attachment_from_tokens(data: bytes, filename: str) -> dict:
    """저장된 OCR JSON 자체를 문서 버전으로 사용한다. 스캔 원본과 구분한다."""
    name = _filename(data, filename)
    rows = read_saved_tokens(data)
    return attachment_from_rows(data, name, rows, source="저장된 OCR (tokens.json)")


def attachment_from_rows(data: bytes, filename: str, rows: Iterable[dict], *, source="CLOVA OCR 응답") -> dict:
    name = _filename(data, filename)
    line_counts = defaultdict(int)
    lines = []
    for page, tokens in ocr_word_lines(rows):
        words = []
        parts = []
        start = 0
        for token in tokens:
            word = " ".join(token["텍스트"].split())
            parts.append(word)
            words.append((start, start + len(word), token))
            start += len(word) + 1
        line_counts[page] += 1
        lines.append(_Line(page, line_counts[page], " ".join(parts), words))
    if source.startswith("저장된 OCR") and any(
        re.search(r"등기사항(?:전부|일부)증명서", line.text.replace(" ", "")) for line in lines
    ):
        tokens = [token for line in lines for _, _, token in line.words]
        return extract_registry(tokens, name, hashlib.sha256(data).hexdigest(), source)
    return _attachment(data, name, source, lines)


def attachment_from_lines(data: bytes, filename: str, lines: Iterable[tuple[int, str]]) -> dict:
    name = _filename(data, filename)
    counts = defaultdict(int)
    text_lines = []
    for page, raw in lines:
        text = " ".join(raw.split())
        if text:
            counts[page] += 1
            text_lines.append(_Line(page, counts[page], text, []))
    return _attachment(data, name, "PDF 텍스트 레이어", text_lines)


def _field_values(label, text, page):
    if label == "단지명":
        if text and len(text) <= 100:
            yield "document.complex_name", text, 0, len(text)
        return
    if label.endswith(("소재지", "주소")):
        for _, address in document_addresses([(page, text)]):
            start = text.index(address)
            kind = "road" if re.search(r"(?:로|길)\s*\d+(?:-\d+)?$", address) else "lot"
            yield "contract.address." + kind, address, start, start + len(address)
    # 지번 주소의 법정동은 숫자 동 표기가 아니다. 원문에 동·호가 따로 있으면 보존한다.
    for attr, unit, pattern in (("dong", "동", _DONG), ("ho", "호", _HO)):
        for match in pattern.finditer(text):
            yield "contract.address." + attr, match[1] + unit, match.start(), match.end()


def _evidence(digest, field, value, start, end, fragments):
    covered = []
    tokens = []
    for offset, line in fragments:
        if end <= offset or start >= offset + len(line.text):
            continue
        covered.append(line)
        tokens.extend(token for left, right, token in line.words
                      if start < offset + right and offset + left < end)
    first, last = covered[0], covered[-1]
    bbox = None
    if tokens:
        bbox = [min(t["왼쪽"] for t in tokens), min(t["위"] for t in tokens),
                max(t["오른쪽"] for t in tokens), max(t["아래"] for t in tokens)]
    return {
        "evidence_id": f"{digest}:p{first.page}:l{first.number}:{field}:{start}",
        "field": field, "value": value, "page": first.page, "line": first.number, "end_line": last.number,
        "bbox": bbox, "bbox_unit": tokens[0]["좌표 단위"] if tokens else None,
        "status": "read",
    }


def _attachment(data, filename, source, lines):
    digest = hashlib.sha256(data).hexdigest()
    attachment = {"filename": filename, "source": source, "saved_response": source.startswith("저장된 OCR"),
                  "doc_version_hash": digest, "evidence": [], "warnings": []}
    in_property = False
    for i, line in enumerate(lines):
        if i == 0 or lines[i - 1].page != line.page:
            in_property = False
        if _PURPOSE.search(line.text):
            in_property = True
        elif _OTHER_SECTION.match(line.text):
            in_property = False
        label_match = _LABEL.match(line.text)
        if not in_property or not label_match:
            continue
        label = label_match["label"]
        value_start = label_match.end()
        text = line.text
        fragments = [(0, line)]
        # OCR/PDF에서 표 제목과 값, 또는 도로명과 건물번호가 두 줄로 나뉜 경우.
        if i + 1 < len(lines) and lines[i + 1].page == line.page:
            following = lines[i + 1]
            value = text[value_start:]
            address_head = label.endswith(("소재지", "주소")) and not document_addresses([(line.page, value)])
            if (not value or address_head) and not _LABEL.match(following.text) and not _OTHER_SECTION.match(following.text):
                fragments.append((len(text) + 1, following))
                text += " " + following.text
                if not value:
                    value_start += 1
        for field, value, left, right in _field_values(label, text[value_start:], line.page):
            attachment["evidence"].append(
                _evidence(digest, field, value, value_start + left, value_start + right, fragments))
    _resolve_evidence(attachment)
    return attachment


def _resolve_evidence(attachment):
    evidence = attachment["evidence"]
    base_pages = {ev["page"] for ev in evidence if ev["field"] in {"contract.address.road", "contract.address.lot"}}
    values = defaultdict(set)
    page_inputs = defaultdict(set)
    for ev in evidence:
        if ev["field"].startswith("contract.address."):
            if ev["page"] not in base_pages:
                ev["status"] = "unlinked"
                continue
            page_inputs[ev["page"]].add((ev["field"], ev["value"]))
        values[ev["field"]].add(ev["value"])
    conflicts = {field for field, distinct in values.items() if len(distinct) > 1}
    # 한 쪽에서도 함께 확인되지 않은 주소·동·호를 이어 붙이면 다른 목적물이 될 수 있다.
    combined = set().union(*page_inputs.values())
    different_pages = bool(page_inputs) and combined not in page_inputs.values()
    ambiguous_address = different_pages or any(field.startswith("contract.address.") for field in conflicts)
    if ambiguous_address:
        attachment["warnings"].append("목적물 주소 또는 동·호 후보가 여러 개여서 규칙 입력을 보류했습니다.")
    if any(ev["status"] == "unlinked" for ev in evidence):
        attachment["warnings"].append("같은 쪽에서 목적물 주소를 확인할 수 없는 동·호는 규칙 입력에서 제외했습니다.")
    if "document.complex_name" in conflicts:
        attachment["warnings"].append("문서에 단지명이 여러 개 있어 담당자 확인이 필요합니다.")
    for ev in evidence:
        if ev["field"] in conflicts or ambiguous_address and ev["field"].startswith("contract.address."):
            ev["status"] = "conflict"
    if not base_pages:
        attachment["warnings"].append("임대차 목적물의 주소 행을 확인할 수 없어 규칙에 주소를 전달하지 않았습니다.")


def check_input_from_attachment(attachment: dict) -> CheckInput:
    address_values = {}
    for ev in attachment["evidence"]:
        field = ev["field"]
        if ev["status"] == "read" and field in {
            "contract.address.road", "contract.address.lot", "contract.address.dong", "contract.address.ho"
        }:
            address_values[field.rsplit(".", 1)[1]] = ev["value"]
    if not (address_values.get("road") or address_values.get("lot")):
        return CheckInput()
    case = CheckInput(contract=Contract(address=Address(**address_values), terms_section_reviewed=False))
    for document in attachment.get("supplements", []):
        if document["parent_doc_version_hash"] != attachment["doc_version_hash"]:
            raise ValueError("보완 서류가 현재 계약서 버전에 연결되어 있지 않습니다.")
        kind = document["kind"]
        prefix = kind + ".address."
        values = {e["field"]: e["value"] for e in document["evidence"] if e["status"] == "read"}
        address = Address(**{k.removeprefix(prefix): v for k, v in values.items() if k.startswith(prefix)})
        if kind == "registry":
            case.registry_title_address = address
        elif kind == "ledger":
            case.ledger = BuildingLedger(address=address, main_use=values.get("ledger.main_use"))
    return case
