"""Search saved questions within the current case and document version."""
from __future__ import annotations

import re

from app.core.agent.models import QUICK
from app.core.agent.multilingual import LANGUAGES, folded, reply_plan
from app.core.agent.review_checks import approval_block, normalized

CONCEPTS = {
    "deposit": ("보증금", "security deposit", "lease deposit", "deposit", "tien dat coc", "tien coc"),
    "down": ("계약금", "down payment", "downpayment", "khoan tra truoc", "thanh toan khi ky"),
    "name": ("임대인", "기명", "이름", "landlord", "chu nha", "ben cho thue"),
    "cancel": ("말소", "취소선", "cancel", "xoa muc"),
    "secured": ("채권최고액", "존속", "담보", "mortgage cap", "secured amount", "bao dam"),
    "attachment": ("압류", "왑류", "seizure"),
}


def concepts(question):
    return {k for k, words in CONCEPTS.items() if any(word in question for word in words)}


def bigrams(question):
    compact = re.sub(r"[^\w]", "", question)
    return {compact[i:i+2] for i in range(len(compact) - 1)}


def similarity(query, candidate):
    if query == candidate:
        return 1.0
    a, b = concepts(query), concepts(candidate)
    letters, other = bigrams(query), bigrams(candidate)
    lexical = len(letters & other) / (len(letters | other) or 1)
    if a and b:
        if not a & b:
            return 0
        return .55 * len(a & b) / len(a | b) + .25 * len(a & b) / len(a) + .2 * lexical
    return lexical


def current_terms(query, case):
    # A rank from a different register section cannot support an answer.
    ids = set(re.findall(r"(?:case|real)-\d+", query))
    if ids - {case["case_id"].lower()}:
        return False
    ranks = {(r["section"], r["rank"]) for r in case["evidence"] if r.get("rank")}
    requested = {(s, int(n)) for s, n in re.findall(r"(갑구|을구)\s*(\d+)\s*번", query)}
    for n, section in re.findall(r"(?:entry|muc(?: so)?) (\d+) (?:in section|trong phan|o phan) ([ab])\b", query):
        requested.add(({"a": "갑구", "b": "을구"}[section], int(n)))
    return requested <= ranks


def search_history(case, question, tickets, language="ko"):
    query = folded(question)
    if not query or len(question) > 500 or language not in LANGUAGES or not current_terms(query, case):
        return [], None
    archive = {}
    for t in sorted(tickets, key=lambda t: max((s.at for s in t.steps), default=t.received_at), reverse=True):
        if (t.case_id != case["case_id"] or t.source_version != case["version"] or
                t.status not in ("승인", "발송(모의)") or approval_block(t, case)):
            continue
        archive.setdefault((folded(t.text), t.language or "ko"), t)
    ranked = []
    for (key, _), t in archive.items():
        score = similarity(query, key)
        if score >= .38:
            ranked.append((score, t))
    candidates = [t for _, t in sorted(ranked, key=lambda item: item[0], reverse=True)[:3]]
    matches = [{"question": t.text, "source": "담당자 처리 · " + t.status, "case_id": t.case_id,
                "route": t.route, "ticket_id": t.id} for t in candidates]
    if not candidates:
        return matches, None
    if query == folded(case["query"]) and language == "ko":
        sentences = case["draft"]["sentences"]
    else:
        plan = reply_plan(case, question, language)
        sentences = plan["sentences"] if plan["route"] == QUICK else []
    if sentences:
        for t in candidates:
            if (t.language or "ko") != language:
                continue
            approved = {normalized(line) for line in t.draft.splitlines()}
            if all(normalized(s["sentence"]) in approved for s in sentences):
                return matches, {"route": QUICK, "sentences": sentences, "ticket_id": t.id}
    return matches, None
