"""답변 생성기 검증. 실제 OpenAI를 부르지 않고 가짜 클라이언트로 흐름과 검사만 확인한다."""
import json
from types import SimpleNamespace

import pytest

from app.core.rag import answer as answer_module
from app.core.rag.answer import NO_MODEL, NOT_FOUND, SOURCES_ONLY, SYSTEM_PROMPT, answer, build_user_message, check
from app.core.rag.index import get_kb

QUESTION = "성남시 소액임차인 보증금 기준이 얼마예요?"


class FakeClient:
    """정해 둔 답을 차례로 돌려주는 가짜 OpenAI 클라이언트."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        content = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


@pytest.fixture(scope="module")
def kb():
    return get_kb()


def good_reply():
    return {"answer": "성남시는 보증금이 1억4천500만원 이하이면 소액임차인에 해당합니다.", "citations": ["law-decree-11"], "found": True}


def test_no_evidence_means_no_llm_call_and_contacts():
    client = FakeClient()
    result = answer("강아지 산책 얼마나 시켜야 해요?", client=client)
    assert not result.found and result.text == NOT_FOUND and not client.calls and not result.llm_used
    assert any("1533-8119" in c.line for c in result.contacts)
    assert "1533-8119" in result.to_markdown()


def test_good_answer_passes_and_sources_come_from_chunk_metadata(kb):
    client = FakeClient(good_reply())
    result = answer(QUESTION, client=client)
    assert result.found and not result.problems and len(client.calls) == 1
    assert [c.id for c in result.citations] == ["law-decree-11"]
    assert kb.by_id["law-decree-11"].citation in result.to_markdown()
    assert "법률 자문이 아닙니다" in result.to_markdown()


def test_prompt_carries_only_retrieved_chunks_and_the_rules(kb):
    client = FakeClient(good_reply())
    answer(QUESTION, client=client)
    system, user = client.calls[0]["messages"]
    assert system["content"] == SYSTEM_PROMPT and "자료에 없는 사실" in SYSTEM_PROMPT
    assert 'id="law-decree-11"' in user["content"] and QUESTION in user["content"]
    assert client.calls[0]["temperature"] == 0


def test_wrong_figure_triggers_one_retry_then_passes():
    bad = {"answer": "성남시는 보증금이 1억5천만원 이하이면 소액임차인입니다.", "citations": ["law-decree-11"], "found": True}
    client = FakeClient(bad, good_reply())
    result = answer(QUESTION, client=client)
    assert result.found and "1억4천500만원" in result.text and len(client.calls) == 2
    assert "자료에 없는 숫자: 1억5천만원" in client.calls[1]["messages"][-1]["content"]


def test_two_failures_fall_back_to_sources_only():
    bad = {"answer": "이 집은 안전합니다. 문의는 02-123-4567.", "citations": ["law-decree-11"], "found": True}
    client = FakeClient(bad, bad)
    result = answer(QUESTION, client=client)
    assert result.text == SOURCES_ONLY and result.citations and result.contacts
    assert any("단정 표현" in p for p in result.problems) and any("전화번호" in p for p in result.problems)
    assert "안전합니다" not in result.to_markdown() and "02-123-4567" not in result.to_markdown()


def test_made_up_citation_is_rejected():
    bad = {"answer": "소액임차인 기준은 법에 정해져 있습니다.", "citations": ["law-act-999"], "found": True}
    client = FakeClient(bad, bad)
    result = answer(QUESTION, client=client)
    assert result.text == SOURCES_ONLY and "넘겨준 자료를 하나도 인용하지 않음" in result.problems


def test_llm_may_say_not_found():
    client = FakeClient({"answer": "자료에 해당 내용이 없습니다.", "citations": [], "found": False})
    result = answer(QUESTION, client=client)
    assert not result.found and result.text == NOT_FOUND and result.contacts and result.llm_used


def test_broken_json_falls_back():
    client = FakeClient("죄송합니다", "{")
    result = answer(QUESTION, client=client)
    assert result.text == SOURCES_ONLY and "응답 형식 오류" in result.problems[0]


def test_check_accepts_figures_from_the_question_and_table_phone_numbers(kb):
    cited = [kb.by_id["law-decree-10"]]
    assert check("보증금 2억원이라면 4천800만원까지가 기준입니다. 전세피해 지원센터(1533-8119)에 물어보세요.", cited, "보증금 2억원인데요") == []
    assert check("보증금 2억원이라면 5천만원까지 받습니다.", cited, "보증금 2억원인데요") == ["자료에 없는 숫자: 5천만원"]
    assert check("민법 제132조와는 다른 이야기입니다.", cited) == []


def test_user_message_marks_case_chunks_as_cases(kb):
    message = build_user_message("질문", [kb.by_id["case-klac-08"]])
    assert '종류="사례"' in message and "대한법률구조공단" in message


def test_missing_key_shows_sources_instead_of_crashing(monkeypatch, tmp_path):
    from app.core.rag import embedding
    monkeypatch.delenv("LEASE_OFFLINE", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(embedding, "ENV_FILE", tmp_path / ".env")
    result = answer(QUESTION)
    assert result.text == NO_MODEL and result.citations and not result.llm_used
    assert "OPENAI_API_KEY" in result.problems[0]


def test_env_file_supplies_the_key(monkeypatch, tmp_path):
    import os
    from app.core.rag import embedding
    monkeypatch.delenv("LEASE_OFFLINE", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    (tmp_path / ".env").write_text("# 주석\nOPENAI_API_KEY='sk-test'\n", encoding="utf-8")
    monkeypatch.setattr(embedding, "ENV_FILE", tmp_path / ".env")
    embedding.openai_client()
    assert os.environ["OPENAI_API_KEY"] == "sk-test"
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_answer_lists_glossary_terms_it_used():
    reply = {"answer": "을구의 근저당권은 채권최고액만큼 집에 잡힌 담보입니다.", "citations": ["term-geunjeodang"], "found": True}
    result = answer("근저당이 뭐예요?", client=FakeClient(reply))
    assert result.found and "geunjeodang" in {t.key for t in result.terms}
    assert "**용어 풀이**" in result.to_markdown()


def test_model_that_rejects_temperature_is_called_again_without_it(monkeypatch):
    """gpt-6.2-astra처럼 temperature=0을 받지 않는 모델도 호출이 끊기지 않아야 한다."""
    from app.core.rag import chat

    class Rejected(Exception):
        pass

    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        if "temperature" in kwargs:
            raise Rejected("Unsupported value: 'temperature' does not support 0 with this model.")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(chat, "BadRequestError", Rejected)
    monkeypatch.setattr(chat, "_NO_TEMPERATURE", set())

    assert chat.complete(client, "model-x", [], {}) == "{}"
    assert ["temperature" in c for c in calls] == [True, False]
    # 한 번 거절한 모델에는 다시 묻지 않는다
    assert chat.complete(client, "model-x", [], {}) == "{}"
    assert ["temperature" in c for c in calls] == [True, False, False]


def test_stored_embeddings_from_another_model_are_ignored(tmp_path):
    """벡터 길이가 다른(다른 모델로 만든) 임베딩 파일이 남아 있어도 검색이 깨지지 않고 낱말 검색으로 돈다."""
    import shutil

    import numpy as np

    from app.core.rag.index import KB_DIR, KnowledgeBase

    kb_dir = tmp_path / "knowledge"
    shutil.copytree(KB_DIR, kb_dir, ignore=shutil.ignore_patterns("raw", "embeddings.npy", "embedding_ids.json"))
    kb = KnowledgeBase(kb_dir)
    np.save(kb_dir / "embeddings.npy", np.zeros((len(kb.chunks), 1536), dtype=np.float32))
    (kb_dir / "embedding_ids.json").write_text(json.dumps([c.id for c in kb.chunks]), encoding="utf-8")
    assert KnowledgeBase(kb_dir).embeddings is None
