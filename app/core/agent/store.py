"""티켓 저장소(SQLite)와 담당자 처리. 에이전트가 만든 초안은 담당자가 승인해야만 발송 상태가 된다."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.core.agent.models import HUMAN, Ticket

# 담당자 행동 → (처리 후 상태, 그 행동을 할 수 있는 상태)
ACTIONS = {
    "편집": ("검토 대기", ("검토 대기",)),
    "승인": ("승인", ("검토 대기",)),
    "발송": ("발송(모의)", ("승인",)),            # 실제로 보내지 않는다. 발송함에 쌓기만 한다
    "보완 요청": ("보완 요청", ("검토 대기",)),
    "이관": ("이관", ("검토 대기",)),
    "다시 열기": ("검토 대기", ("승인", "보완 요청", "이관")),
}


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        self.db = sqlite3.connect(str(path), check_same_thread=False)   # 화면(Streamlit)은 요청마다 스레드가 다르다
        self.db.execute("CREATE TABLE IF NOT EXISTS tickets (id TEXT PRIMARY KEY, received_at TEXT, category TEXT, "
                        "route TEXT, status TEXT, priority INTEGER, knowledge_gap INTEGER, payload TEXT)")
        self.db.commit()

    def save(self, ticket: Ticket) -> None:
        self.db.execute("INSERT OR REPLACE INTO tickets VALUES (?,?,?,?,?,?,?,?)",
                        (ticket.id, ticket.received_at.isoformat(), ticket.category, ticket.route, ticket.status,
                         int(ticket.priority), int(ticket.knowledge_gap), json.dumps(ticket.to_dict(), ensure_ascii=False)))
        self.db.commit()

    def get(self, ticket_id: str) -> Ticket:
        row = self.db.execute("SELECT payload FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            raise KeyError(ticket_id)
        return Ticket.from_dict(json.loads(row[0]))

    def list(self, status: str | None = None, route: str | None = None) -> list[Ticket]:
        """먼저 볼 건(피해·긴급)이 위, 그다음 접수 순."""
        sql, args = "SELECT payload FROM tickets WHERE 1=1", []
        for column, value in (("status", status), ("route", route)):
            if value:
                sql += f" AND {column} = ?"
                args.append(value)
        rows = self.db.execute(sql + " ORDER BY priority DESC, received_at", args).fetchall()
        return [Ticket.from_dict(json.loads(r[0])) for r in rows]

    def act(self, ticket_id: str, action: str, actor: str = HUMAN, note: str = "", draft: str | None = None) -> Ticket:
        """담당자 처리. '편집'은 draft에 고친 글을 준다. 고친 글도 숫자·전화번호·단정 표현 검사를 다시 거친다."""
        if action not in ACTIONS:
            raise ValueError(f"모르는 처리: {action}")
        ticket = self.get(ticket_id)
        new_status, allowed = ACTIONS[action]
        if ticket.status not in allowed:
            raise ValueError(f"'{ticket.status}' 상태에서는 '{action}'을 할 수 없습니다")
        if action == "편집":
            if not draft or not draft.strip():
                raise ValueError("편집에는 고친 글이 필요합니다")
            ticket.draft, ticket.draft_by = draft.strip(), f"{ticket.draft_by} + 담당자 수정"
            ticket.problems = self._recheck(ticket)
            note = note or ("고친 글 검사 통과" if not ticket.problems else "고친 글에서 확인할 점: " + "; ".join(ticket.problems))
        if action == "승인" and not ticket.draft.strip():
            raise ValueError("회신 초안이 비어 있어 승인할 수 없습니다")
        ticket.status = new_status
        ticket.log(actor, action, note)
        self.save(ticket)
        return ticket

    @staticmethod
    def _recheck(ticket: Ticket) -> list[str]:
        from app.core.rag.answer import check
        from app.core.rag.index import get_kb
        kb = get_kb()
        cited = [kb.by_id[c["id"]] for c in ticket.citations if c["id"] in kb.by_id]
        findings = " ".join(f["summary"] for f in ticket.findings)
        return check(ticket.draft, cited, " ".join([ticket.text, findings, *ticket.facts]))

    def reprocess(self, ticket_id: str, new: Ticket, actor: str = HUMAN) -> Ticket:
        """같은 문의를 다시 처리한 결과(new)로 바꾼다. 번호와 앞선 이력은 남긴다."""
        old = self.get(ticket_id)
        if old.status == "발송(모의)":
            raise ValueError("이미 발송한 건은 다시 처리할 수 없습니다")
        old.log(actor, "재처리", "같은 문의를 처음부터 다시 처리")
        new.id, new.received_at, new.steps = old.id, old.received_at, old.steps + new.steps
        self.save(new)
        return new

    def clear(self) -> None:
        self.db.execute("DELETE FROM tickets")
        self.db.commit()

    def outbox(self) -> list[Ticket]:
        return self.list(status="발송(모의)")

    def knowledge_gaps(self) -> list[str]:
        """자료에서 근거를 못 찾은 질문들. 지식베이스에 무엇을 더 넣을지 정할 때 본다."""
        rows = self.db.execute("SELECT payload FROM tickets WHERE knowledge_gap = 1 ORDER BY received_at").fetchall()
        return [json.loads(r[0])["text"] for r in rows]

    def summary(self) -> dict:
        """운영 현황: 종류별·배정별·상태별 건수."""
        out = {}
        for column in ("category", "route", "status"):
            out[column] = dict(self.db.execute(f"SELECT {column}, COUNT(*) FROM tickets GROUP BY {column}").fetchall())
        return out
