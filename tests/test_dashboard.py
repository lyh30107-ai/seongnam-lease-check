"""Isolated, offline checks for the inbox projection and the demo launcher."""
from datetime import timedelta

from app.core.agent import Store, Ticket
from app.core.agent.models import now
from app.ui.dashboard import dashboard_data
from scripts.demo_inbox import seed


def test_dashboard_is_empty_without_tickets():
    data = dashboard_data([])
    assert data["rows"] == []
    assert data["page"] == "홈" and data["selected"] is None


def test_dashboard_projects_newest_first_without_source_or_draft():
    t = Ticket("<img onerror=alert(1)>", draft="비공개 초안", attachment={"filename": "example"})
    old = Ticket("이전 문의", priority=True, received_at=now()-timedelta(days=1))
    rows = dashboard_data([old, t])["rows"]
    assert [r["id"] for r in rows] == [t.id, old.id]
    assert rows[0]["attached"] and rows[0]["text"] == t.text
    assert not {"attachment", "draft", "steps", "source_version"}.intersection(rows[0])


def test_offline_demo_does_not_duplicate_or_replace_actions(monkeypatch):
    monkeypatch.setenv("LEASE_OFFLINE", "1")
    db = Store()
    seed(db)
    assert len(db.list()) == 18 and len(db.list(status="검토 대기")) == 12
    assert sum(t.priority for t in db.list(status="검토 대기")) == 2
    db.act("LOCAL-CASE-06", "보완 요청")
    seed(db)
    assert len(db.list()) == 18 and db.get("LOCAL-CASE-06").status == "보완 요청"
    assert not db.outbox()
