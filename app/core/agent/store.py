"""티켓 저장소(SQLite)와 담당자 처리. 에이전트가 만든 초안은 담당자가 승인해야만 발송 상태가 된다."""
from __future__ import annotations

import json
import sqlite3
from threading import RLock
from functools import wraps
from pathlib import Path

from app.core.agent.models import HUMAN, Ticket
from app.core.agent.review_checks import review_token

# 담당자 행동 → (처리 후 상태, 그 행동을 할 수 있는 상태)
ACTIONS = {
    "편집": ("검토 대기", ("검토 대기",)),
    "승인": ("승인", ("검토 대기",)),
    "발송": ("발송(모의)", ("승인",)),            # 실제로 보내지 않는다. 발송함에 쌓기만 한다
    "보완 요청": ("보완 요청", ("검토 대기",)),
    "이관": ("이관", ("검토 대기",)),
    "다시 열기": ("검토 대기", ("승인", "보완 요청", "이관")),
}


def serialized(fn):
    @wraps(fn)
    def run(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return run


def transaction(fn):
    """직전 상태 조회부터 상태·이력 기록까지 다른 SQLite 연결의 쓰기도 직렬화한다."""
    @wraps(fn)
    def run(self, *args, **kwargs):
        with self._lock, self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return fn(self, *args, **kwargs)
    return run


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        self._lock = RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)   # 화면(Streamlit)은 요청마다 스레드가 다르다
        self.db.execute("CREATE TABLE IF NOT EXISTS tickets (id TEXT PRIMARY KEY, received_at TEXT, category TEXT, "
                        "route TEXT, status TEXT, priority INTEGER, knowledge_gap INTEGER, payload TEXT)")
        self.db.execute("CREATE TABLE IF NOT EXISTS outbox (ticket_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        self.db.execute("INSERT OR IGNORE INTO outbox SELECT id, payload FROM tickets WHERE status='발송(모의)'")
        self.db.commit()

    @transaction
    def save(self, ticket: Ticket) -> None:
        if ticket.status != "검토 대기":
            raise ValueError("문의는 검토 대기로 접수하고, 승인과 발송은 담당자 처리로 기록해야 합니다.")
        self._insert(ticket, replace=False)
        if self.get(ticket.id) != ticket:
            raise ValueError("이미 접수된 문의입니다. 기존 티켓은 편집 또는 재처리해 주세요.")

    @transaction
    def open_case(self, case_id: str) -> Ticket:
        from app.core.agent.saved_cases import make_ticket
        ticket = make_ticket(case_id)
        self._insert(ticket, replace=False)
        return self.get(ticket.id)

    def _insert(self, ticket: Ticket, replace: bool) -> None:
        operation = "REPLACE" if replace else "IGNORE"
        self.db.execute(f"INSERT OR {operation} INTO tickets VALUES (?,?,?,?,?,?,?,?)",
                        (ticket.id, ticket.received_at.isoformat(), ticket.category, ticket.route, ticket.status,
                         int(ticket.priority), int(ticket.knowledge_gap), json.dumps(ticket.to_dict(), ensure_ascii=False)))

    @serialized
    def get(self, ticket_id: str) -> Ticket:
        row = self.db.execute("SELECT payload FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            raise KeyError(ticket_id)
        return Ticket.from_dict(json.loads(row[0]))

    @serialized
    def list(self, status: str | None = None, route: str | None = None) -> list[Ticket]:
        """먼저 볼 건(피해·긴급)이 위, 그다음 접수 순."""
        sql, args = "SELECT payload FROM tickets WHERE 1=1", []
        for column, value in (("status", status), ("route", route)):
            if value:
                sql += f" AND {column} = ?"
                args.append(value)
        rows = self.db.execute(sql + " ORDER BY priority DESC, received_at", args).fetchall()
        return [Ticket.from_dict(json.loads(r[0])) for r in rows]

    @transaction
    def act(self, ticket_id: str, action: str, actor: str = HUMAN, note: str = "", draft: str | None = None,
            *, confirmed_version: str = "", expected_version: str = "") -> Ticket:
        """담당자 처리. '편집'은 draft에 고친 글을 준다. 고친 글도 숫자·전화번호·단정 표현 검사를 다시 거친다."""
        if action not in ACTIONS:
            raise ValueError(f"모르는 처리: {action}")
        ticket = self.get(ticket_id)
        before = ticket.draft
        if expected_version and review_token(ticket) != expected_version:
            raise ValueError("다른 검토자가 내용을 변경했습니다. 다시 확인하세요.")
        new_status, allowed = ACTIONS[action]
        if ticket.status not in allowed:
            raise ValueError(f"'{ticket.status}' 상태에서는 '{action}'을 할 수 없습니다")
        if ticket.source_version:
            from app.core.agent.saved_cases import handoff_summary, load_case
            from app.core.agent.models import EXPERT, NEED_INFO
            from app.core.agent.review_checks import approval_block
            case = load_case(ticket.case_id, ticket.source_version)
            if action in ("승인", "발송"):
                reason = approval_block(ticket, case)
                if reason:
                    raise ValueError(reason)
            if action == "편집" and not ticket.draft:
                raise ValueError("검토할 회신 초안이 없습니다.")
            if action == "이관":
                if ticket.route == NEED_INFO:
                    raise ValueError("원문을 먼저 보완해야 합니다.")
                ticket.route, ticket.priority = EXPERT, True
                from app.core.agent.multilingual import display_case
                scoped = display_case(ticket, case)
                ticket.handoff_note = handoff_summary(ticket, case, rows=scoped["evidence"])
                note = ticket.handoff_note
            if action == "보완 요청":
                if ticket.route != NEED_INFO:
                    raise ValueError("자료 보완으로 배정된 문의가 아닙니다.")
                note = "\n".join(ticket.missing)
            if action == "승인":
                note = "원문·인용·초안 확인 완료 · " + ticket.source_version[:12]
        if action == "편집":
            if not draft or not draft.strip():
                raise ValueError("편집에는 고친 글이 필요합니다")
            ticket.draft = draft.strip()
            if "담당자 수정" not in ticket.draft_by:
                ticket.draft_by += " + 담당자 수정"
            if ticket.source_version:
                problem = approval_block(ticket, case)
                ticket.problems = [problem] if problem else []
                note = f"수정 전\n{before}\n수정 후\n{ticket.draft}\n검사 결과 · {problem or '통과'}"
            else:
                ticket.problems = self._recheck(ticket)
            note = note or ("고친 글 검사 통과" if not ticket.problems else "고친 글에서 확인할 점: " + "; ".join(ticket.problems))
        if action in ("승인", "발송") and ticket.approval_blocker:
            raise ValueError(ticket.approval_blocker)
        if action == "승인" and confirmed_version != review_token(ticket):
            raise ValueError("현재 원문과 회신 초안을 다시 확인하세요.")
        ticket.status = new_status
        if action == "편집":
            ticket.log(actor, action, note, before=before, after=ticket.draft)
        else:
            ticket.log(actor, action, note)
        self._insert(ticket, replace=True)
        if action == "발송":
            self.db.execute("INSERT INTO outbox SELECT id, payload FROM tickets WHERE id=?", (ticket.id,))
        return ticket

    @staticmethod
    def _recheck(ticket: Ticket) -> list[str]:
        from app.core.rag.answer import check
        from app.core.rag.index import get_kb
        kb = get_kb()
        cited = [kb.by_id[c["id"]] for c in ticket.citations if c["id"] in kb.by_id]
        findings = " ".join(f["summary"] for f in ticket.findings)
        return check(ticket.draft, cited, " ".join([ticket.text, findings, *ticket.facts]))

    @transaction
    def reprocess(self, ticket_id: str, new: Ticket, actor: str = HUMAN, *, expected_version: str = "") -> Ticket:
        """같은 문의를 다시 처리한 결과(new)로 바꾼다. 번호와 앞선 이력은 남긴다."""
        old = self.get(ticket_id)
        if expected_version and review_token(old) != expected_version:
            raise ValueError("다른 검토자가 내용을 변경했습니다. 다시 확인하세요.")
        if old.status == "발송(모의)":
            raise ValueError("이미 발송한 건은 다시 처리할 수 없습니다")
        if old.attachment != new.attachment:
            raise ValueError("재처리에는 처음 접수한 서류 버전과 판독 근거를 사용해야 합니다")
        if old.source_version:
            from app.core.agent.saved_cases import load_case, make_ticket
            from app.core.agent.multilingual import new_ticket
            if new.case_id != old.case_id or not new.source_version:
                raise ValueError("같은 저장 사례로만 재처리할 수 있습니다.")
            new = new_ticket(load_case(old.case_id), old.text, old.language) if old.language else make_ticket(old.case_id)
            new.steps = [s for s in new.steps if s.action != "기명 정정" or s not in old.steps]
        return self._replace_review(old, new, actor, "재처리", "같은 문의를 처음부터 다시 처리")

    @transaction
    def supplement(self, ticket_id: str, new_ticket: Ticket, expected_version: str, actor: str = HUMAN) -> Ticket:
        old = self.get(ticket_id)
        if old.status == "발송(모의)":
            raise ValueError("이미 발송한 티켓에는 서류를 추가할 수 없습니다.")
        if old.text != new_ticket.text or old.case_id != new_ticket.case_id or not old.attachment or not new_ticket.attachment:
            raise ValueError("같은 문의의 계약서에만 서류를 추가할 수 있습니다.")
        base, incoming = old.attachment.copy(), new_ticket.attachment.copy()
        previous = base.pop("supplements", [])
        updated = incoming.pop("supplements", [])
        if base != incoming or updated[:len(previous)] != previous:
            raise ValueError("원래 접수한 계약서와 보완서류의 판독 근거를 유지해야 합니다.")
        if updated == previous and previous:
            return old
        if not expected_version or review_token(old) != expected_version:
            raise ValueError("다른 검토자가 내용을 변경했습니다. 다시 확인하세요.")
        additions = updated[len(previous):]
        if (not additions or new_ticket.status != "검토 대기" or
                any(doc.get("parent_doc_version_hash") != base["doc_version_hash"] for doc in additions)):
            raise ValueError("현재 계약서 버전에 연결된 보완서류가 필요합니다.")
        from app.core.agent.property_sources import with_supplement
        validated = old.attachment
        for doc in additions:
            validated = with_supplement(validated, doc)
        if validated != new_ticket.attachment:
            raise ValueError("보완서류가 기존 문서와 중복되거나 연결 근거가 다릅니다.")
        note = ", ".join(doc["kind"] + " " + doc["doc_version_hash"][:12] for doc in additions)
        return self._replace_review(old, new_ticket, actor, "보완서류 연결", note)

    def _replace_review(self, old: Ticket, new: Ticket, actor: str, action: str, note: str) -> Ticket:
        if old.draft != new.draft:
            old.log(actor, "초안 복원", f"수정 전\n{old.draft}\n수정 후\n{new.draft}",
                    before=old.draft, after=new.draft)
        old.log(actor, action, note)
        new.status = "검토 대기"
        new.id, new.received_at, new.steps = old.id, old.received_at, old.steps + new.steps
        self._insert(new, replace=True)
        return new

    @transaction
    def clear(self) -> None:
        self.db.execute("DELETE FROM outbox")
        self.db.execute("DELETE FROM tickets")

    @serialized
    def outbox(self) -> list[Ticket]:
        rows = self.db.execute("SELECT payload FROM outbox ORDER BY rowid").fetchall()
        return [Ticket.from_dict(json.loads(payload)) for (payload,) in rows]

    @serialized
    def knowledge_gaps(self) -> list[str]:
        """자료에서 근거를 못 찾은 질문들. 지식베이스에 무엇을 더 넣을지 정할 때 본다."""
        rows = self.db.execute("SELECT payload FROM tickets WHERE knowledge_gap = 1 ORDER BY received_at").fetchall()
        return [json.loads(r[0])["text"] for r in rows]

    @serialized
    def summary(self) -> dict:
        """운영 현황: 종류별·배정별·상태별 건수."""
        out = {}
        for column in ("category", "route", "status"):
            out[column] = dict(self.db.execute(f"SELECT {column}, COUNT(*) FROM tickets GROUP BY {column}").fetchall())
        return out
