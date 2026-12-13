"""Local-only preview. Populate an empty demo file without ever touching the normal inbox."""
import json
import os
import sys
from contextlib import closing
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.core.agent import Inquiry, Store, handle
from app.core.agent.models import now
from app.core.agent.property_review import from_structured
from app.core.agent.review_checks import review_token
from app.core.agent.saved_cases import make_ticket
from app.core.rules.models import CheckInput


def seed(db):
    if db.list():
        return
    staged = Store()
    with closing(staged.db):
        populate(staged)
        # Publish the complete batch once, even if two demo windows start together.
        with db.db:
            db.db.execute("BEGIN IMMEDIATE")
            if not db.db.execute("SELECT 1 FROM tickets LIMIT 1").fetchone():
                db.db.executemany("INSERT INTO tickets VALUES (?,?,?,?,?,?,?,?)",
                                  staged.db.execute("SELECT * FROM tickets"))
                db.db.executemany("INSERT INTO outbox (ticket_id, payload) VALUES (?,?)",
                                  staged.db.execute("SELECT ticket_id, payload FROM outbox"))


def populate(db):
    fixtures = ROOT / "tests" / "fixtures"
    sample = json.loads((fixtures / "sample_case.json").read_text(encoding="utf-8"))
    sample.pop("_comment", None)
    form = CheckInput.from_dict(sample)
    examples = [json.loads(s) for s in (fixtures / "inquiries.jsonl").read_text(encoding="utf-8").splitlines() if s]
    # Sample times and reviewer actions are for the demonstration only.
    rows = [
        (9, 4, ""), ("CASE-01", 13, ""), (6, 21, ""), (0, 32, ""),
        (7, 46, ""), ("REAL-01", 65, ""), ("CASE-02", 85, ""), ("CASE-03", 98, ""),
        ("CASE-06", 119, ""), (5, 127, ""), (1, 144, ""), (4, 178, ""),
        ("계약서에 적혀 있는 월세와 관리비를 알려주세요.", 195, "승인"),
        ("전세 계약서를 검토해 주실 수 있을까요?", 208, "보완 요청"),
        (10, 230, "이관"), ("계약서에 나와 있는 잔금 지급일이 언제인가요?", 256, "승인"),
        ("계약서에 적혀 있는 임대인 이름을 확인해 주세요.", 285, "승인"),
        ("계약서에 적혀 있는 임대차 기간이 궁금합니다.", 330, "승인"),
    ]
    start = now()
    for key, minutes, action in rows:
        if isinstance(key, str) and key.startswith(("CASE-", "REAL-")):
            t = make_ticket(key)
        else:
            row = examples[key] if isinstance(key, int) else {"text": key, "case": "적혀" in key or "나와" in key}
            inquiry = Inquiry(row["text"], form if row["case"] else None, "가상 사례" if row["case"] else None)
            t = handle(inquiry, use_model=False)
            if inquiry.case:
                t.document_fields = from_structured(asdict(form))
        t.received_at = start - timedelta(minutes=minutes)
        for s in t.steps:
            if s.action != "기명 정정":
                s.at = t.received_at
        db.save(t)
        if action:
            db.act(t.id, action, actor="시연 담당자", expected_version=review_token(t),
                   confirmed_version=review_token(t) if action == "승인" else "")


def demo_database():
    path = ROOT / "app" / "data" / "demo.sqlite"
    normal = Path(os.getenv("LEASE_INBOX_DB") or path.with_name("inbox.sqlite")).expanduser()
    if path.is_symlink() or (path.exists() and path.stat().st_nlink > 1) or normal.resolve() == path.resolve():
        raise SystemExit("시연 DB가 다른 파일 또는 일반 검토함과 연결되어 있습니다. 별도 demo.sqlite 파일을 사용하세요.")
    return path


if __name__ == "__main__":
    os.environ["LEASE_OFFLINE"] = "1"
    path = demo_database()
    demo = Store(path)
    with closing(demo.db):
        seed(demo)
    os.environ["LEASE_INBOX_DB"] = str(path)
    os.environ["LEASE_DEMO"] = "1"
    os.chdir(ROOT)
    os.execv(sys.executable, [sys.executable, "-m", "streamlit", "run", "app/ui/inbox.py",
                              "--server.address", "127.0.0.1", "--browser.gatherUsageStats", "false"])
