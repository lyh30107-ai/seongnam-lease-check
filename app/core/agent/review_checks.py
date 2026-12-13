"""Fail-closed checks for the five saved inquiry scenarios. No network or answer key."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime

from app.core.agent.models import QUICK

SALUTATIONS = {"안녕하세요.", "감사합니다.", "문의해 주셔서 감사합니다."}


def verdict(row, case):
    """Return a display state, readable values, and any unresolved issue."""
    field = row["field"]
    value = row["normalized_value"]
    if case["case_id"] == "REAL-01":
        ref = row["source"]["mismatch_reference"]
        if ref is None:
            return "확인 필요", [("로컬 OCR", row["raw_text"])], "갑구 6번의 말소 대상 확인이 필요합니다."
        return "판독 충돌", [("로컬 OCR", row["raw_text"]), ("불일치 기록", ref)], (
            f"갑구 5번의 OCR ‘{row['raw_text']}’와 검증 기록 ‘{ref}’가 다릅니다.")
    try:
        a, b = row["readings"]
        if field in ("deposit", "down_payment"):
            pairs = [("CLOVA OCR", f"{a:,}원"), ("OpenAI", f"{b:,}원")]
            ok = a == b == value and type(a) is int and type(b) is int
        elif field in ("original_name", "lessor_name", "correction_event"):
            pairs = [("저장 모델", b), ("원문 대조", a)]
            related = [r for r in case["evidence"] if r["document"] == row["document"]]
            event, = [r for r in related if r["field"] == "correction_event"]
            change = event["confirmation"]
            ok = (change["confirmed_by"] == "user" and change["original"] == b and change["confirmed"] == a
                  and change["version"] == row["doc_version_hash"] and isinstance(a, str) and a.strip()
                  and datetime.fromisoformat(change["confirmed_at"]).tzinfo is not None
                  and all((x["page"], x["rank"], x["readings"]) == (row["page"], row["rank"], [a, b])
                          and x["normalized_value"] == (b if x["field"] == "original_name" else a)
                          for x in related))
            if ok and row["status"] == "confirmed":
                return "사용자 정정 완료", pairs, ""
        else:
            def describe(entry):
                if entry["kind"] == "cancellation":
                    return f"을구 {entry['target_rank']}번 말소"
                if entry["status"] == "cancelled":
                    return f"{entry['rank']}번 말소 · 취소선 확인" if entry["struck_through"] else "취소선 미확인"
                return f"{entry['cap_krw']:,}원 존속"
            pairs = [("로컬 판독", describe(a)), ("OpenAI", describe(b))]
            ok = (a == b and (a["page"], a["rank"]) == (row["page"], row["rank"])
                  and row["section"] == "을구" and row["document"] == "registry")
            if field == "cancellation_target":
                ok = ok and a["kind"] == "cancellation" and a["target_rank"] == value and a["status"] == "recorded"
            elif field == "cancelled_target_row":
                ok = ok and a["kind"] == "mortgage" and a["rank"] == value and a["status"] == "cancelled" and a["struck_through"] is True
            elif field == "remaining_max_claim":
                ok = ok and a["kind"] == "mortgage" and a["status"] == "active" and a["cap_krw"] == value and a["struck_through"] is False
            else:
                ok = False
        if ok and row["status"] == "confirmed":
            return "판독 일치", pairs, ""
        return "판독 충돌", pairs, f"{row['row']}의 판독값 또는 정정 근거가 일치하지 않습니다."
    except (KeyError, TypeError, ValueError, AttributeError):
        return "확인 필요", [], f"{row['row']}의 대조 자료가 불완전합니다."


def issues(case):
    rows = case["evidence"]
    if not rows:
        return ["회신에 필요한 원문이 없습니다. 자료 보완을 요청하세요."]
    errors = [reason for r in rows if (reason := verdict(r, case)[2])]
    fields = {r["field"]: r for r in rows}
    if case["case_id"] == "CASE-03":
        if not errors and (set(fields) != {"cancellation_target", "cancelled_target_row", "remaining_max_claim"}
                           or fields["cancellation_target"]["normalized_value"] != fields["cancelled_target_row"]["rank"]
                           or len({r["rank"] for r in rows}) != 3
                           or case.get("active_totals") != [fields["remaining_max_claim"]["normalized_value"]] * 2):
            errors.append("말소 연결 또는 존속 채권최고액 합계가 일치하지 않습니다.")
    elif case["case_id"] == "CASE-02":
        if ({(r["document"], r["field"]) for r in rows} != {
                (doc, f) for doc in ("contract", "registry") for f in ("original_name", "lessor_name", "correction_event")}
                or len({r["normalized_value"] for r in rows if r["field"] == "lessor_name"}) != 1):
            errors.append("계약서와 등기부의 기명 정정 근거를 모두 확인하세요.")
    elif case["case_id"] == "CASE-01" and set(fields) != {"deposit", "down_payment"}:
        errors.append("보증금 또는 계약금의 근거가 없습니다.")
    if not errors and case["route"]["queue"] == "general" and not _sentences_match_evidence(case):
        errors.append("회신의 사실 문장과 해당 문서·행의 인용이 일치하지 않습니다.")
    return list(dict.fromkeys(errors))


def _sentences_match_evidence(case):
    """다른 문장의 근거를 서로 바꿔도 전체 ID 집합은 같으므로 문장별로 대조한다."""
    rows = case["evidence"]
    if case["case_id"] == "CASE-02":
        templates = {
            "original_name": "계약서 임대인과 등기부 소유자의 이름을 처음에는 모두 {}로 읽었습니다.",
            "lessor_name": "계약서 임대인과 등기부 소유자의 이름은 원문에서 모두 {}로 확인했습니다.",
            "correction_event": "계약서 임대인과 등기부 소유자의 이름 표기는 원문 대조 후 {}로 정정했습니다.",
        }
        expected = {}
        for field, template in templates.items():
            group = [row for row in rows if row["field"] == field]
            values = {row["normalized_value"] for row in group}
            if len(values) != 1:
                return False
            expected[template.format(values.pop())] = {row["evidence_id"] for row in group}
    else:
        expected = {normalized(row["claim"]): {row["evidence_id"]} for row in rows}
    seen = set()
    for item in case["draft"]["sentences"]:
        line = normalized(item["sentence"])
        ids = item["evidence_ids"]
        if line in SALUTATIONS and not ids:
            continue
        if line in seen or expected.get(line) != set(ids) or len(ids) != len(set(ids)):
            return False
        seen.add(line)
    return seen == expected.keys()


def review_token(ticket):
    payload = json.dumps(ticket.to_dict(), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def normalized(line):
    return " ".join(line.strip().split())


def references(case):
    return {normalized(s["sentence"]): s["evidence_ids"] for s in case["draft"]["sentences"] if s["evidence_ids"]}


def approval_block(ticket, case):
    if ticket.case_id != case["case_id"] or ticket.source_version != case["version"]:
        return "문의 또는 근거 버전이 달라졌습니다. 다시 확인하세요."
    if ticket.language:
        from app.core.agent.multilingual import GREETINGS, reply_plan
        try:
            plan = reply_plan(case, ticket.text, ticket.language)
        except ValueError as exc:
            return str(exc)
        if plan["route"] != QUICK or ticket.route != QUICK:
            return plan["reason"] if plan["route"] != QUICK else "전문 검토로 이관한 문의입니다."
        facts = [normalized(line) for line in ticket.draft.splitlines()
                 if line.strip() and normalized(line) not in GREETINGS[ticket.language]]
        if not plan["ids"] or facts != [normalized(s["sentence"]) for s in plan["sentences"]]:
            return "수정한 사실 문장과 해당 언어의 원문 인용이 맞지 않습니다."
        return ""
    if ticket.text != case["query"]:
        return "문의 또는 근거 버전이 달라졌습니다. 다시 확인하세요."
    problems = issues(case)
    if problems:
        return " ".join(problems)
    if ticket.route != QUICK or case["route"]["queue"] != "general":
        return "일반 회신 검토 건만 승인할 수 있습니다."
    refs = references(case)
    if not case.get("validation", {}).get("ok") or not refs or {
            eid for ids in refs.values() for eid in ids} != {r["evidence_id"] for r in case["evidence"]}:
        return "검증된 초안 또는 필수 인용이 누락됐습니다."
    factual = [normalized(line) for line in ticket.draft.splitlines()
               if line.strip() and normalized(line) not in SALUTATIONS]
    if factual != list(refs):
        return "수정한 사실 문장과 인용 근거가 맞지 않습니다. 검증된 문장을 복원하거나 전문 검토로 넘기세요."
    return ""
