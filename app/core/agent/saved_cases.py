"""Read the offline review bundles exported from the document evidence project."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from app.core.agent.models import DOCUMENT, EXPERT, NEED_INFO, QUICK, RULE, Step, Ticket
from app.core.agent.review_checks import issues

APP = Path(__file__).resolve().parents[2]
CASES_DIR = APP / "data" / "review_cases"
CASES = {
    "CASE-01": "보증금과 계약금",
    "CASE-02": "임대인 이름 정정",
    "CASE-03": "근저당 말소와 존속액",
    "REAL-01": "압류 말소 판독 충돌",
    "CASE-06": "계약서 자료 보완",
}
QUEUES = {"general": QUICK, "specialist_review": EXPERT, "needs_info": NEED_INFO}
DOCUMENTS = {"contract": "계약서", "registry": "등기부"}


def image_path(row):
    name = row["image_ref"]
    case = row["case_id"]
    folder = APP / "ui" / "assets" if case == "CASE-01" else CASES_DIR
    path = folder / name
    if (case not in CASES or not name.startswith(case + "-") or path.suffix != ".png"
            or path.name != name or path.resolve().parent != folder.resolve()):
        raise ValueError("사례에 연결된 이미지 경로가 올바르지 않습니다.")
    if case == "REAL-01" and name != f"REAL-01-masked-{row['page']}.png":
        raise ValueError("마스킹한 등기부만 표시할 수 있습니다.")
    return path


def load_case(case_id, version=""):
    if case_id not in CASES:
        raise ValueError("검토할 수 없는 사례입니다.")
    try:
        data = (CASES_DIR / f"{case_id}.json").read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if version and version != digest:
            raise ValueError("저장된 근거가 변경되었습니다. 재처리 후 다시 확인하세요.")
        case = json.loads(data)
        if case["case_id"] != case_id or case["route"]["queue"] not in QUEUES:
            raise ValueError("사례 정보가 일치하지 않습니다.")
        if case["tool_status"] not in ("ok", "not_found", "found"):
            raise ValueError("근거 조회 오류입니다. 자료를 확인한 후 다시 처리하세요.")
        if (case_id == "CASE-06") != (not case["evidence"]):
            raise ValueError("이 사례의 승인된 근거 범위를 확인하세요.")
        ids = set()
        versions = {}
        for row in case["evidence"]:
            eid = row["evidence_id"]
            document = row["document"]
            prefix = f"{case_id}:{document}:p{row['page']}:"
            x0, y0, x1, y1 = row["bbox"]
            if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                raise ValueError("원문 근거 좌표가 올바르지 않습니다.")
            if (row["case_id"] != case_id or document not in DOCUMENTS or eid in ids
                    or not eid.startswith(prefix) or not eid.endswith(":" + row["field"])):
                raise ValueError("사례·문서·쪽·항목 연결을 확인하세요.")
            if case_id == "REAL-01" and (document, row["section"], row["page"], row["rank"]) not in (
                ("registry", "갑구", 3, 5), ("registry", "갑구", 4, 6)
            ):
                raise ValueError("허용한 갑구 범위를 벗어났습니다.")
            if versions.setdefault(document, row["doc_version_hash"]) != row["doc_version_hash"]:
                raise ValueError("같은 문서에 두 가지 버전이 있습니다.")
            if hashlib.sha256(image_path(row).read_bytes()).hexdigest() != row["image_hash"]:
                raise ValueError("원문 이미지가 변경되었습니다.")
            ids.add(eid)
        if set(case["route"]["evidence_ids"]) != ids or any(
            not set(sentence["evidence_ids"]) <= ids for sentence in case["draft"]["sentences"]
        ):
            raise ValueError("원문과 인용 근거가 일치하지 않습니다.")
        case["version"] = digest
        return case
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError("저장 자료를 읽지 못했습니다. 로컬 파일을 확인한 후 재시도하세요.") from exc


def make_ticket(case_id):
    case = load_case(case_id)
    route = QUEUES[case["route"]["queue"]]
    errors = issues(case)
    if not case["evidence"]:
        route = NEED_INFO
    elif errors:
        route = EXPERT
    ticket = Ticket(case["query"], case_id, id=f"LOCAL-{case_id}", source_version=case["version"],
                    category=DOCUMENT, category_by="AI 저장 응답", category_reason=CASES[case_id],
                    priority=route == EXPERT, route=route, route_reasons=errors or [case["route"]["reason"]])
    text = "\n".join(item["sentence"] for item in case["draft"]["sentences"])
    if route == QUICK:
        ticket.draft = text
        ticket.draft_by = RULE if case["draft_method"] == "template" else "AI 저장 응답"
        ticket.facts = [row["claim"] for row in case["evidence"]]
    elif route == NEED_INFO:
        ticket.missing = [text]
    elif route == EXPERT:
        ticket.handoff_note = handoff_summary(ticket, case)
    if case_id == "CASE-02" and not errors:
        for row in case["evidence"]:
            if row["field"] == "correction_event":
                change = row["confirmation"]
                detail = (f"{DOCUMENTS[row['document']]} {row['page']}쪽 {row['row']} · "
                          f"{change['original']} → {change['confirmed']}")
                ticket.steps.append(Step(datetime.fromisoformat(change["confirmed_at"]), "사용자", "기명 정정", detail))
    ticket.log(RULE, "저장 문의 접수", case_id)
    ticket.log(ticket.category_by, "분류", ticket.category_reason)
    ticket.log(RULE, "원문 연결", f"근거 {len(case['evidence'])}건 · {route}")
    if ticket.handoff_note:
        ticket.log(RULE, "전문 검토 자동 배정", ticket.handoff_note)
    if ticket.draft:
        ticket.log(ticket.draft_by, "초안 작성", "검증된 문서 기재 내용 사용")
    return ticket


def handoff_summary(ticket, case, *, rows=None):
    reasons = issues(case) or ticket.problems or ["일반 문의 담당자가 추가 검토를 요청했습니다."]
    lines = []
    source_rows = case["evidence"] if rows is None else rows
    for row in source_rows:
        label = f"{row['section']} {row['rank']}번" if row["rank"] else row["row"]
        lines.append(f"{DOCUMENTS[row['document']]} {row['page']}쪽 {label} · {row['raw_text']}")
    task = ("취소선과 말소 대상 순위를 원문에서 확인하세요." if ticket.case_id == "REAL-01"
            else "회신 전에 원문과 판독값을 대조하세요.")
    return "\n".join(["우선순위 높음 · " + " ".join(reasons), *lines, task])
