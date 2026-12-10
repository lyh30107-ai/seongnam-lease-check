"""검색 평가. 실행: python -m tests.rag_eval.run_eval [-v] [--embed]

--embed: 임베딩 색인(scripts/kb/build_index.py로 만든 것)까지 써서 평가한다. OPENAI_API_KEY 필요.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from app.core.rag.retrieve import search

QUESTIONS = Path(__file__).with_name("questions.jsonl")


def evaluate(verbose: bool = False, embed_query=None) -> dict:
    rows = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
    hit = answerable = refused = refusable = wrongly_refused = 0
    for row in rows:
        result = search(row["q"], k=4, embed_query=embed_query)
        ids = [c.id for c in result.chunks]
        if row["refuse"]:
            refusable += 1
            refused += not result.found
            ok = not result.found
        else:
            answerable += 1
            ok = bool(set(ids) & set(row["expect"]))
            hit += ok
            wrongly_refused += not result.found
        if verbose or not ok:
            print(f"{'OK ' if ok else 'MISS'} coverage={result.coverage:4.2f} found={result.found!s:<5} {row['q']}\n      {ids}")
    return dict(hit_at_4=hit / answerable, hits=hit, answerable=answerable,
                refused=refused, refusable=refusable, wrongly_refused=wrongly_refused)


if __name__ == "__main__":
    embed_query = None
    if "--embed" in sys.argv:
        from app.core.rag.embedding import make_embed_query
        embed_query = make_embed_query()
    summary = evaluate(verbose="-v" in sys.argv, embed_query=embed_query)
    print(f"기대 조각이 상위 4개에 든 질문: {summary['hits']}/{summary['answerable']}")
    print(f"답하면 안 되는 질문을 거절: {summary['refused']}/{summary['refusable']}")
    print(f"답할 수 있는데 거절한 질문: {summary['wrongly_refused']}/{summary['answerable']}")
    if embed_query:
        print("※ 임베딩을 켜면 검색 단계는 뚜렷이 무관한 질문만 거른다. 나머지 범위 밖 질문은 답변 모델이 거절한다"
              "(끝 결과는 python -m tests.rag_eval.run_answer_eval).")
