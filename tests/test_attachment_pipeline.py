"""첨부 근거를 접수·점검·재처리할 때 시연 자료나 API가 섞이지 않는지 확인한다."""
import hashlib
import json

import pytest

from app.core.agent import Inquiry, Store, Ticket, handle
from app.core.agent import pipeline
from app.core.agent.attachments import attachment_from_tokens
from app.core.agent.models import CHECK, NEED_INFO
from app.core.rules.models import CheckInput


def ocr_attachment(road="서판교로 29", dong="918동"):
    lines = ["임대차 목적물 표시", f"소재지 {road}", "단지명 판교원마을", f"조회할 동 {dong}"]
    words = [{"text": line, "confidence": 0.99, "bbox_norm": [0.1, i / 10, 0.9, i / 10 + 0.04]}
             for i, line in enumerate(lines)]
    data = json.dumps({"pages": [{"page": 1, "tokens": words}]}, ensure_ascii=False).encode()
    return attachment_from_tokens(data, "계약서_tokens.json"), hashlib.sha256(data).hexdigest()


def test_actual_case_passed_to_rules_and_reloaded(tmp_path, monkeypatch):
    attachment, digest = ocr_attachment()
    rule_inputs = []
    run_checks = pipeline.run_checks

    def observed(case):
        rule_inputs.append(case)
        return run_checks(case)

    monkeypatch.setattr(pipeline, "run_checks", observed)
    ticket = handle(Inquiry("이 계약을 점검해 주세요", attachment=attachment), use_model=False)
    assert len(rule_inputs) == 1
    case = rule_inputs[0]
    assert case.contract.address.road == "서판교로 29" and case.contract.address.dong == "918동"
    assert case.registry is None and case.ledger is None and case.contract.deposit is None
    assert (ticket.category, ticket.route) == (CHECK, NEED_INFO)
    assert ticket.attachment["doc_version_hash"] == digest
    findings = {f["rule"]: f for f in ticket.findings}
    assert list(findings) == [f"R{i}" for i in range(1, 11)]
    assert all(f["status"] == "확인 불가" and f["missing"] for f in findings.values())
    assert findings["R2"]["values"] == {"계약서": {"road": "서판교로 29", "lot": None, "dong": "918동", "ho": None}}
    fields = {e["field"] for e in attachment["evidence"] if e["evidence_id"] in findings["R2"]["evidence_ids"]}
    assert fields == {"contract.address.road", "contract.address.dong"}
    assert all(not f["evidence_ids"] for rule, f in findings.items() if rule != "R2")
    db = tmp_path / "tickets.db"
    store = Store(db)
    store.save(ticket)
    store.db.close()
    restored = Store(db)
    old = restored.get(ticket.id)
    assert old.attachment == attachment and old.findings == ticket.findings
    again = handle(Inquiry(old.text, attachment=old.attachment), use_model=False)
    replay = restored.reprocess(old.id, again)
    assert replay.id == ticket.id and replay.attachment == attachment and replay.findings == old.findings
    with pytest.raises(ValueError, match="보완"):
        restored.act(ticket.id, "승인")
    assert restored.outbox() == []


def test_same_filename_different_version_never_replaces_ticket_evidence():
    first, _ = ocr_attachment()
    other, _ = ocr_attachment("야탑로 81", "123동")
    store = Store()
    question = "계약을 점검해 주세요"
    original = handle(Inquiry(question, attachment=first), use_model=False)
    store.save(original)
    new = handle(Inquiry(question, attachment=other), use_model=False)
    with pytest.raises(ValueError, match="서류 버전"):
        store.reprocess(original.id, new)
    assert store.get(original.id).attachment == first
    with pytest.raises(ValueError, match="함께 지정"):
        handle(Inquiry(question, case=CheckInput(), attachment=first), use_model=False)


def test_offline_general_inquiry_and_old_ticket(monkeypatch):
    from app.core.rag import embedding

    def forbidden(*args):
        pytest.fail("규칙 모드에서 모델 또는 임베딩에 연결했습니다")

    monkeypatch.setattr(embedding, "openai_client", forbidden)
    ticket = handle("성남시 소액임차인 보증금 기준이 얼마예요?", use_model=False, embed_query=forbidden)
    assert ticket.citations and ticket.category_by == "규칙" and ticket.draft_by == "규칙"
    old_payload = ticket.to_dict()
    del old_payload["attachment"]
    assert Ticket.from_dict(old_payload).attachment is None
