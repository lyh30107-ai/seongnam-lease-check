"""Saved-case workflow regression tests. No external APIs, fixture answers or live inbox."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from shutil import copytree

import pytest

from app.core.agent import saved_cases
from app.core.agent.models import QUICK, EXPERT, NEED_INFO
from app.core.agent.review_checks import approval_block, issues, review_token, verdict
from app.core.agent.saved_cases import CASES, load_case, make_ticket
from app.core.agent.store import Store


@pytest.fixture
def bundle(monkeypatch, tmp_path):
    root = tmp_path / "cases"
    copytree(saved_cases.CASES_DIR, root)
    monkeypatch.setattr(saved_cases, "CASES_DIR", root)
    return root


def test_only_existing_cases_and_snapshots_are_reused():
    db = Store()
    for cid in CASES:
        ticket = db.open_case(cid)
        assert db.open_case(cid) == ticket
    assert len(db.list()) == 5
    assert [len(db.list(route=r)) for r in (QUICK, EXPERT, NEED_INFO)] == [3, 1, 1]
    with pytest.raises(ValueError):
        db.open_case("../CASE-04")


@pytest.mark.parametrize("cid", ["CASE-01", "CASE-02", "CASE-03"])
def test_human_confirmation_required(cid):
    db = Store()
    ticket = db.open_case(cid)
    case = load_case(cid)
    assert not approval_block(ticket, case)
    with pytest.raises(ValueError, match="다시 확인"):
        db.act(ticket.id, "승인")
    db.act(ticket.id, "승인", confirmed_version=review_token(ticket))
    assert db.act(ticket.id, "발송").status == "발송(모의)"


@pytest.mark.parametrize("cid", ["REAL-01", "CASE-06"])
def test_no_override_with_checkbox(cid):
    db = Store()
    ticket = db.open_case(cid)
    with pytest.raises(ValueError, match="왑류|자료 보완"):
        db.act(ticket.id, "승인", confirmed_version=review_token(ticket))
    assert not db.outbox()


def test_comparison_is_per_location():
    case = load_case("CASE-01")
    first, second = case["evidence"]
    assert first["readings"] == [150000000, 150000000]
    assert second["readings"] == [15000000, 15000000]
    assert first["bbox"][3] < second["bbox"][1]
    first["readings"][1], second["readings"][1] = second["readings"][1], first["readings"][1]
    assert len(issues(case)) == 2


@pytest.mark.parametrize("cid", ["CASE-01", "CASE-02", "CASE-03"])
def test_swapped_sentence_citations_block_approval(cid):
    case = load_case(cid)
    first, second = case["draft"]["sentences"][:2]
    first["evidence_ids"], second["evidence_ids"] = second["evidence_ids"], first["evidence_ids"]
    assert issues(case)
    assert approval_block(make_ticket(cid), case)


def test_two_connections_cannot_edit_or_send_same_version_twice(tmp_path):
    path = tmp_path / "review.sqlite"
    db = Store(path)
    ticket = db.open_case("CASE-01")

    def simultaneous(action, version, **kwargs):
        barrier = Barrier(2)

        def run():
            other = Store(path)
            try:
                barrier.wait(timeout=5)
                return other.act(ticket.id, action, expected_version=version, **kwargs).id
            except ValueError:
                return None
            finally:
                other.db.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run) for _ in range(2)]
            return [f.result() for f in futures]

    assert simultaneous("편집", review_token(ticket), draft=ticket.draft + "\n감사합니다.").count(ticket.id) == 1
    reviewed = db.get(ticket.id)
    approved = db.act(ticket.id, "승인", confirmed_version=review_token(reviewed))
    assert simultaneous("발송", review_token(approved)).count(ticket.id) == 1
    assert [t.id for t in db.outbox()] == [ticket.id]
    assert sum(s.action == "발송" for s in db.get(ticket.id).steps) == 1


def test_confirmation_must_cover_both_documents():
    case = load_case("CASE-02")
    assert all(verdict(r, case)[0] == "사용자 정정 완료" for r in case["evidence"])
    del case["evidence"][-1]["confirmation"]
    assert issues(case)


def test_cancellation_graph_and_cap():
    case = load_case("CASE-03")
    assert not issues(case)
    assert case["active_totals"] == [60000000, 60000000]
    case["active_totals"][0] += 90000000
    assert issues(case)
    case = load_case("CASE-03")
    for entry in case["evidence"][2]["readings"]:
        entry["target_rank"] = 2
    case["evidence"][2]["normalized_value"] = 2
    assert issues(case)


def test_stale_document_cannot_be_sent(bundle):
    db = Store()
    ticket = db.open_case("CASE-01")
    db.act(ticket.id, "승인", confirmed_version=review_token(ticket))
    path = bundle / "CASE-01.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="변경"):
        db.act(ticket.id, "발송")
    assert not db.outbox()


def test_source_and_case_isolation(bundle):
    path = bundle / "REAL-01.json"
    case = json.loads(path.read_text())
    case["evidence"][0]["section"] = "을구"
    path.write_text(json.dumps(case))
    with pytest.raises(ValueError, match="갑구"):
        load_case("REAL-01")
    assert not load_case("CASE-06")["evidence"]
    path = bundle / load_case("CASE-03")["evidence"][0]["image_ref"]
    path.write_bytes(b"replaced")
    with pytest.raises(ValueError, match="이미지"):
        load_case("CASE-03")


def test_edit_invalidates_confirmation_and_blocks_unverified_facts():
    db = Store()
    t = db.open_case("CASE-01")
    initial = review_token(t)
    t = db.act(t.id, "편집", draft="안녕하세요.\n" + t.draft)
    assert not t.problems
    with pytest.raises(ValueError, match="다시 확인"):
        db.act(t.id, "승인", confirmed_version=initial)
    t = db.act(t.id, "편집", draft=t.draft.replace("150,000,000", "15,000,000"))
    assert t.problems
    with pytest.raises(ValueError, match="수정한"):
        db.act(t.id, "승인", confirmed_version=review_token(t))
    with pytest.raises(ValueError, match="같은 저장"):
        db.reprocess(t.id, make_ticket("CASE-02"))


def test_specialist_assignment_and_handoff_persist(tmp_path):
    path = tmp_path / "inbox.sqlite"
    db = Store(path)
    ticket = db.open_case("REAL-01")
    assert ticket.route == EXPERT and ticket.priority and ticket.status == "검토 대기"
    assert all(text in ticket.handoff_note for text in ("갑구 5번", "갑구 6번", "왑류", "압류", "우선순위 높음"))
    assert "을구" not in ticket.handoff_note
    assert not ticket.draft
    db.act(ticket.id, "이관", actor="담당자A")
    saved = Store(path).open_case("REAL-01")
    assert saved.status == "이관" and saved.steps[-1].actor == "담당자A"
    assert saved.steps[-1].note == saved.handoff_note
    with pytest.raises(ValueError):
        db.act(ticket.id, "이관")
    assert not db.outbox()
    assert db.act(ticket.id, "다시 열기").status == "검토 대기"


def test_general_conflict_overrides_original_route(bundle):
    path = bundle / "CASE-01.json"
    case = json.loads(path.read_text())
    case["evidence"][0]["readings"][1] = 15000000
    path.write_text(json.dumps(case))
    db = Store()
    t = db.open_case("CASE-01")
    assert t.route == EXPERT and t.priority and not t.draft
    with pytest.raises(ValueError, match="판독값"):
        db.act(t.id, "승인", confirmed_version=review_token(t))


def test_user_correction_and_edit_history_preserved():
    db = Store()
    t = db.open_case("CASE-02")
    events = [s for s in t.steps if s.action == "기명 정정"]
    assert len(events) == 2
    assert all(s.actor == "사용자" and "류하니 → 류하늬" in s.note and s.at.isoformat().endswith("+09:00")
               for s in events)
    changed = db.act(t.id, "편집", actor="상담1", draft=t.draft + "\n감사합니다.")
    assert changed.steps[-1].actor == "상담1"
    assert "수정 전\n" + t.draft in changed.steps[-1].note
    assert "수정 후\n" + changed.draft in changed.steps[-1].note
    restored = db.reprocess(t.id, make_ticket("CASE-02"))
    assert [s for s in restored.steps if s.action == "기명 정정"] == events
    assert restored.draft == t.draft and restored.status == "검토 대기"
    assert "류하니" in restored.draft and "류하늬" in restored.draft
    with pytest.raises(ValueError, match="다른 검토자"):
        db.act(t.id, "편집", draft=changed.draft, expected_version=review_token(t))


def test_missing_document_is_not_a_failed_tool_or_handoff(bundle):
    db = Store()
    t = db.open_case("CASE-06")
    assert not t.priority and not t.handoff_note
    with pytest.raises(ValueError, match="보완"):
        db.act(t.id, "이관")
    assert "보증금" in db.act(t.id, "보완 요청").steps[-1].note
    path = bundle / "CASE-06.json"
    case = json.loads(path.read_text())
    case["tool_status"] = "tool_error"
    path.write_text(json.dumps(case))
    with pytest.raises(ValueError, match="조회 오류"):
        make_ticket("CASE-06")


def test_local_inbox_flow(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("LEASE_OFFLINE", "1")
    monkeypatch.setenv("LEASE_INBOX_DB", str(tmp_path / "isolated.sqlite"))
    app = AppTest.from_file(str(saved_cases.APP / "ui/inbox.py"), default_timeout=10).run()

    def button(label):
        return next(b for b in app.button if b.label == label)

    for cid in CASES:
        app.button(key="saved_" + cid).click().run()
        assert not app.exception
        if cid in ("REAL-01", "CASE-06"):
            assert not any(b.label == "회신 승인" for b in app.button)
            assert any("review-disabled" in h.proto.body and "title=" in h.proto.body for h in app.get("html"))
            button("전문 이관 확정" if cid == "REAL-01" else "보완 요청 확정").click().run()
            assert not app.exception
            button("다시 열기").click().run()
        else:
            assert button("회신 승인").disabled
            if cid == "CASE-01":
                button("계약서 1쪽 · 계약금").click().run()
                assert any("15,000,000원" in h.proto.body and "CLOVA OCR" in h.proto.body for h in app.get("html"))
            next(c for c in app.checkbox if c.label.startswith("원문과")).check().run()
            assert not button("회신 승인").disabled
            button("회신 승인").click().run()
            assert not app.exception and button("모의 발송")
            button("다시 열기").click().run()
            assert button("회신 승인").disabled
