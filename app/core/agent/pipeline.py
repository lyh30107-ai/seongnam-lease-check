"""문의 하나를 처리해 티켓을 만든다: 접수 → 분류 → 근거 조회·초안 → 배정.

배정(decide_route)은 규칙이다. AI의 판단을 그대로 믿지 않고, 초안이 어떻게 만들어졌는지를 보고 정한다.
에이전트는 어떤 경우에도 회신을 보내지 않는다. 승인과 발송은 담당자가 한다(store.act).
"""
from __future__ import annotations

from copy import deepcopy

from app.core.agent.attachments import check_input_from_attachment
from app.core.agent.property_sources import address_evidence_ids
from app.core.agent.classify import INSTRUCTION_WORDS, classify
from app.core.agent.models import (AI, CHECK, DOCUMENT, EXPERT, GENERAL, NEED_INFO, OUT_OF_SCOPE, QUICK, RULE, URGENT,
                                   Inquiry, Ticket)
from app.core.rag.answer import CHAT_MODEL, NOT_FOUND, answer
from app.core.rag.contacts import contacts_for, fallback_contacts
from app.core.rag.explain import explain
from app.core.rules.engine import run_checks
from app.core.rules.models import CheckInput
from app.core.rules.result import Status

GREETING = "문의해 주셔서 감사합니다."
OUT_OF_SCOPE_REPLY = ("문의하신 내용은 이 서비스가 안내하는 범위(전·월세 계약 점검, 등기부·계약서 확인, 보증금 보호 제도) 밖이라 "
                      "답변드리기 어렵습니다. 아래 창구에 문의해 보시기 바랍니다.")
URGENT_REPLY = ("보내 주신 내용은 담당자가 먼저 확인하고 연락드리겠습니다. 급하시면 아래 창구에 바로 문의하실 수 있습니다. "
                "계약서, 등기부, 주고받은 문자 같은 자료는 지우지 말고 보관해 주세요.")
NEED_CASE_REPLY = "계약을 점검하려면 아래 자료가 필요합니다. 보내 주시면 이어서 확인해 드리겠습니다."
CORE_DOCS = {"R1": "등기사항증명서(등기부등본)", "R10": "임대차계약서"}   # 이 규칙이 '확인 불가'면 핵심 서류가 없는 것
MAX_UNKNOWN = 5      # '확인 불가'가 이보다 많으면 자료 보완부터 요청한다


def _cite(chunks) -> list[dict]:
    return [{"id": c.id, "label": c.citation, "tier": c.tier} for c in chunks]


def _general(ticket: Ticket, client, model, embed_query, use_model: bool) -> None:
    ticket.log(RULE, "근거 조회", "지식베이스 검색")
    result = answer(ticket.text, client=client, model=model, embed_query=embed_query, use_model=use_model)
    ticket.problems = list(result.problems)
    if not result.found:
        ticket.knowledge_gap = True
        ticket.draft, ticket.draft_by = NOT_FOUND, RULE
        ticket.contacts = [c.line for c in result.contacts]
        ticket.log(AI if result.llm_used else RULE, "근거 조회", "자료에서 답할 근거를 찾지 못함")
        return
    ticket.citations = _cite(result.citations)
    if not result.llm_used:
        ticket.draft, ticket.draft_by, ticket.problems = result.text, RULE, []
        ticket.log(RULE, "초안 작성", "모델 초안 없이 검색한 관련 자료를 첨부")
        return
    if result.problems:
        ticket.draft, ticket.draft_by = result.text, RULE
        ticket.log(RULE, "초안 검사", "통과하지 못해 AI 초안을 버림: " + "; ".join(result.problems))
        return
    ticket.draft, ticket.draft_by = f"{result.text}\n\n{GREETING}", AI
    ticket.log(AI, "초안 작성", f"자료 {len(result.citations)}건 인용")
    ticket.log(RULE, "초안 검사", "출처·숫자·전화번호·단정 표현 검사 통과")


def _check(ticket: Ticket, case: CheckInput | None) -> None:
    if case is None:
        ticket.missing = ["임대차계약서", "등기사항증명서(등기부등본)"]
        ticket.draft, ticket.draft_by = NEED_CASE_REPLY + "\n- " + "\n- ".join(ticket.missing), RULE
        ticket.log(RULE, "근거 조회", "함께 접수된 서류가 없음")
        return
    findings = run_checks(case)
    report = explain(findings, case)
    for item in report.items:
        f = item.finding
        evidence_ids = []
        if ticket.attachment is not None and f.rule_id in ("R2", "R5"):
            evidence_ids = address_evidence_ids(ticket.attachment, f.rule_id, f.values)
        ticket.findings.append({"rule": f.rule_id, "title": f.title, "status": f.status.value, "summary": f.summary,
                                "values": f.values, "missing": f.missing, "evidence_ids": evidence_ids,
                                "details": f.details})
    ticket.missing = list(dict.fromkeys(m for f in findings for m in f.missing))
    evidence = {c.id: c for e in report.items if e.finding.status is Status.CHECK for c in e.evidence[:2]}
    ticket.citations = _cite(evidence.values())
    ticket.log(RULE, "근거 조회", "규칙 엔진 R1~R10 실행: " + ", ".join(f"{k} {v}건" for k, v in report.counts.items() if v))
    lines = ["보내 주신 서류를 점검한 결과입니다.", ""]
    for status in (Status.CHECK, Status.UNKNOWN, Status.NOTE):
        picked = [f for f in findings if f.status is status]
        if picked:
            lines += [f"[{status.value}]"] + [f"- {f.title}: {f.summary}" for f in picked] + [""]
    ok = [f.title for f in findings if f.status is Status.OK]
    if ok:
        lines += ["[이상 없음] " + ", ".join(ok), ""]
    lines += ["이 점검으로 알 수 없는 것: " + ", ".join(s.title for s in report.blind_spots) + ".",
              "이 결과는 받은 서류와 공공데이터로 확인할 수 있는 것만 본 것이며 법률 자문이 아닙니다.", "", GREETING]
    ticket.draft, ticket.draft_by = "\n".join(lines), RULE
    ticket.log(RULE, "초안 작성", "점검 결과를 틀에 넣음")


def _facts(case: CheckInput) -> list[tuple[tuple[str, ...], str]]:
    """서류에서 읽은 값 → (문의에서 찾을 낱말들, 회신 문장). 값이 없는 항목은 만들지 않는다."""
    facts, c, r = [], case.contract, case.registry
    if c:
        address = c.address
        if address.road or address.lot:
            location = " ".join(v for v in (address.road or address.lot, address.dong, address.ho) if v)
            facts.append((("주소", "소재지", "목적물"), f"계약서에서 읽은 목적물 주소는 {location}입니다."))
        if c.deposit is not None:
            facts.append((("보증금",), f"계약서의 보증금은 {c.deposit:,}원으로 읽었습니다."))
        if c.monthly_rent is not None:
            facts.append((("월세", "차임"), f"계약서의 월세는 {c.monthly_rent:,}원으로 읽었습니다."))
        if c.maintenance_fee is not None:
            facts.append((("관리비",), f"계약서의 관리비는 {c.maintenance_fee:,}원으로 읽었습니다."))
        if c.balance_date:
            facts.append((("잔금",), f"계약서의 잔금 지급일은 {c.balance_date.isoformat()}로 읽었습니다."))
        if c.start_date and c.end_date:
            facts.append((("기간", "만기", "언제까지"), f"계약서의 임대차 기간은 {c.start_date.isoformat()}부터 {c.end_date.isoformat()}까지로 읽었습니다."))
        if c.landlords:
            facts.append((("임대인", "집주인"), f"계약서의 임대인은 {', '.join(c.landlords)}(으)로 읽었습니다."))
    if r:
        if r.owners:
            facts.append((("소유자", "주인"), f"등기부의 소유자는 {', '.join(o.name for o in r.owners)}(으)로 읽었습니다."))
        from app.core.rules.reading import entry_line, senior_claims
        claims = senior_claims(r)
        if claims:
            facts.append((("근저당", "채권최고액", "대출", "융자", "을구"),
                          "등기부 을구에서 말소 안 된 권리로 읽은 것: " + "; ".join(entry_line(label, e) for label, e in claims) + "."))
    return facts


def _document(ticket: Ticket, case: CheckInput | None) -> None:
    """서류에 적힌 값을 묻는 문의. 규칙 엔진 입력에 있는 값만 답한다(원문 위치 표시는 검토함 화면의 원문 근거가 맡는다)."""
    if case is None:
        ticket.missing = ["확인할 서류(임대차계약서 또는 등기사항증명서)"]
        ticket.draft, ticket.draft_by = "어느 서류를 확인하면 될지 알 수 없습니다. 서류를 올려 주시면 확인해 드리겠습니다.", RULE
        ticket.log(RULE, "근거 조회", "함께 접수된 서류가 없음")
        return
    lines = [sentence for words, sentence in _facts(case) if any(w in ticket.text for w in words)]
    if not lines:
        ticket.log(RULE, "근거 조회", "문의한 항목을 서류에서 읽은 값 중에 찾지 못함")
        return
    ticket.facts = lines
    ticket.draft, ticket.draft_by = "\n".join([*lines, "", "원본과 다르게 읽은 곳이 있으면 알려 주세요.", GREETING]), RULE
    ticket.log(RULE, "근거 조회", f"서류에서 읽은 값 {len(lines)}건")
    ticket.log(RULE, "초안 작성", "읽은 값을 틀에 넣음")


def decide_route(ticket: Ticket, urgent_words: bool) -> tuple[str, list[str]]:
    """담당자에게 어떻게 넘길지. 위에서부터 먼저 맞는 것으로 정한다."""
    if ticket.category == URGENT or urgent_words:
        why = "피해·긴급 문의로 분류되었습니다." if ticket.category == URGENT else "긴급 상황을 가리키는 낱말이 들어 있습니다."
        return EXPERT, [why, "담당자가 직접 확인하고 회신해야 합니다."]
    if INSTRUCTION_WORDS.search(ticket.text):
        return EXPERT, ["문의에 답변 방식을 지시하는 문장이 들어 있습니다.", "초안이 그 지시를 따르지 않았는지 담당자가 확인합니다."]
    if ticket.category == OUT_OF_SCOPE:
        return QUICK, ["서비스 범위 밖 문의라 정해진 안내문과 상담 창구로 회신합니다."]
    if ticket.category == DOCUMENT:
        if ticket.missing:
            return NEED_INFO, ["확인할 서류가 접수되지 않았습니다."]
        if not ticket.draft:
            return EXPERT, ["문의한 항목을 서류에서 읽은 값 중에 찾지 못했습니다. 담당자가 원문을 직접 확인합니다."]
        return QUICK, ["문의한 항목과 일치하는 읽은 값이 있습니다. 원문과 대조한 뒤 회신합니다."]
    if ticket.category == CHECK:
        statuses = {f["rule"]: f["status"] for f in ticket.findings}
        unknown = [r for r, s in statuses.items() if s == Status.UNKNOWN.value]
        absent = [doc for rule, doc in CORE_DOCS.items() if statuses.get(rule) == Status.UNKNOWN.value]
        if not ticket.findings:
            return NEED_INFO, ["점검할 서류가 접수되지 않았습니다."]
        if absent or len(unknown) > MAX_UNKNOWN:
            if ticket.attachment is not None:
                return NEED_INFO, [f"제출한 서류로 확인할 수 없는 항목이 {len(unknown)}개입니다. 항목별 보완 자료를 확인해 주세요."]
            return NEED_INFO, [f"자료가 부족해 판정하지 못한 항목이 {len(unknown)}개입니다." + (f" 핵심 서류 없음: {', '.join(absent)}." if absent else "")]
        needs = [r for r, s in statuses.items() if s == Status.CHECK.value]
        if needs:
            return EXPERT, [f"점검 결과에 '확인 필요'가 {len(needs)}건 있습니다({', '.join(needs)}).", "이용자에게 알리기 전에 담당자가 내용을 확인합니다."]
        return QUICK, ["점검 결과에 '확인 필요'가 없습니다."] + ([f"자료가 없어 보지 못한 항목 {len(unknown)}개는 회신에 적혀 있습니다."] if unknown else [])
    # 제도 질문
    if ticket.knowledge_gap:
        return EXPERT, ["받은 자료에서 답할 근거를 찾지 못했습니다.", "지식베이스 보완 후보로 기록했습니다."]
    if ticket.problems:
        return EXPERT, ["AI 초안이 자동 검사를 통과하지 못해 관련 자료만 붙였습니다."]
    if ticket.draft_by != AI:
        return EXPERT, ["모델 초안 없이 관련 자료만 첨부되었습니다.", "담당자가 근거를 보고 직접 작성합니다."]
    if any(c["tier"] == "사례" for c in ticket.citations):
        return EXPERT, ["조정 사례를 인용한 답변입니다. 사례를 일반 규칙처럼 읽히지 않게 담당자가 확인합니다."]
    return QUICK, ["법령·가이드 자료를 인용했고 자동 검사를 통과했습니다."]


def handle(inquiry: Inquiry | str, *, case: CheckInput | None = None, client=None, model: str = CHAT_MODEL,
           embed_query=None, use_model: bool = True) -> Ticket:
    """문의 하나를 처리한다. client를 안 주면 환경의 OpenAI 키로 만들고, 키가 없으면 규칙만으로 처리한다."""
    if isinstance(inquiry, str):
        inquiry = Inquiry(inquiry, case)
    case = inquiry.case
    ticket = Ticket(inquiry.text, inquiry.case_id, received_at=inquiry.received_at, attachment=deepcopy(inquiry.attachment))
    if ticket.attachment is not None:
        if case is not None:
            raise ValueError("별도 점검 입력과 업로드 서류를 한 문의에 함께 지정할 수 없습니다")
        case = check_input_from_attachment(ticket.attachment)
        ticket.log(RULE, "접수", f"{ticket.attachment['filename']} · 문서 버전 {ticket.attachment['doc_version_hash']}")
    else:
        ticket.log(RULE, "접수", "서류 함께 접수" if case else "서류 없음")

    if ticket.attachment and ticket.attachment.get("kind") == "registry":
        result = classify(inquiry.text, None, model, has_case=True)
        ticket.category, ticket.category_by, ticket.category_reason = result.category, result.by, result.reason
        ticket.log(result.by, "분류", ticket.category_reason)
        ticket.facts = [f["label"] for f in ticket.attachment["registry_facts"]]
        ticket.route = EXPERT
        ticket.route_reasons = ["등기부 권리의 순위와 말소 대상을 원문에서 대조해야 합니다."]
        ticket.priority = result.urgent_words or result.category == URGENT
        if result.category == URGENT:
            ticket.draft, ticket.draft_by = URGENT_REPLY, RULE
            ticket.contacts = [c.line for c in contacts_for("fraud", "dispute", "legal", include_web=False)]
        ticket.log(RULE, "근거 조회", f"제출한 등기부에서 원문 근거 {len(ticket.attachment['evidence'])}건 연결")
        ticket.log(RULE, "배정", ticket.route_reasons[0])
        return ticket

    if not use_model:
        client, embed_query = None, None
    elif client is None:
        try:
            from app.core.rag.embedding import openai_client
            client = openai_client()
        except (RuntimeError, ImportError):
            client = None
    result = classify(inquiry.text, client, model, has_case=case is not None)
    ticket.category, ticket.category_by, ticket.category_reason = result.category, result.by, result.reason
    ticket.log(result.by, "분류", f"{result.category} — {result.reason}")

    if result.category == GENERAL:
        _general(ticket, client, model, embed_query, use_model)
    elif result.category == CHECK:
        _check(ticket, case)
    elif result.category == URGENT:
        ticket.priority = True
        ticket.draft, ticket.draft_by = URGENT_REPLY, RULE
        ticket.contacts = [c.line for c in contacts_for("fraud", "dispute", "legal", include_web=False)]
        ticket.log(RULE, "초안 작성", "긴급 안내문과 상담 창구")
    elif result.category == OUT_OF_SCOPE:
        ticket.draft, ticket.draft_by = OUT_OF_SCOPE_REPLY, RULE
        ticket.contacts = [c.line for c in fallback_contacts()]
        ticket.log(RULE, "초안 작성", "범위 밖 안내문")
    elif result.category == DOCUMENT:
        _document(ticket, case)

    if result.urgent_words:
        ticket.priority = True
    ticket.route, ticket.route_reasons = decide_route(ticket, result.urgent_words)
    ticket.log(RULE, "배정", f"{ticket.route} — {ticket.route_reasons[0]}")
    return ticket
