"""답변까지 포함한 평가(실제 OpenAI 호출, 요금이 든다). 실행: python -m tests.rag_eval.run_answer_eval [모델] [-v]

검색 평가(run_eval)와 달리 질문을 답변 모델까지 보내 끝 결과를 센다.
  - 답할 수 있는 질문: 답함 / 검사에 걸려 자료만 보여 줌 / 찾지 못함으로 거절
  - 범위 밖 질문: 거절했는지
질문은 heldout.jsonl(별칭을 맞추지 않은 새 질문)과 questions.jsonl의 범위 밖 질문을 쓴다.
답 내용이 맞는지는 이 스크립트가 판단하지 못한다. -v로 답을 출력해 사람이 읽어야 한다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from app.core.rag.answer import CHAT_MODEL, answer
from app.core.rag.embedding import embed, openai_client

HERE = Path(__file__).parent


def load(name: str) -> list[dict]:
    return [json.loads(line) for line in (HERE / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "-v"]
    model, verbose = (args[0] if args else CHAT_MODEL), "-v" in sys.argv
    rows = load("heldout.jsonl") + [r for r in load("questions.jsonl") if r["refuse"]]
    client = openai_client()
    vectors = dict(zip((r["q"] for r in rows), embed(client, [r["q"] for r in rows])))
    answered = sources_only = not_found = refused = cited_expected = 0
    answerable = [r for r in rows if not r["refuse"]]
    for row in rows:
        result = answer(row["q"], client=client, model=model, embed_query=vectors.__getitem__)
        cited = [c.id for c in result.citations]
        if row["refuse"]:
            refused += not result.found
            flag = "OK " if not result.found else "답함!"
        elif not result.found:
            not_found += 1
            flag = "못찾음"
        elif result.problems:
            sources_only += 1
            flag = "자료만"
        else:
            answered += 1
            cited_expected += bool(set(cited) & set(row["expect"]))
            flag = "답함"
        if verbose or flag in ("답함!", "자료만"):
            print(f"[{flag}] {row['q']}\n    {result.text}\n    인용 {cited} {result.problems or ''}")
    print(f"모델 {model}")
    print(f"답할 수 있는 질문 {len(answerable)}개: 답함 {answered} (그중 기대한 자료를 인용 {cited_expected}) / 자료만 {sources_only} / 찾지 못함 {not_found}")
    print(f"범위 밖 질문 {len(rows) - len(answerable)}개: 거절 {refused}")


if __name__ == "__main__":
    main()
