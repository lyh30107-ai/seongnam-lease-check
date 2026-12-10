"""문의 처리 에이전트 시연. 실행: python -m app.core.agent.demo [-v]

tests/fixtures/inquiries.jsonl의 문의를 차례로 처리해 분류·배정 결과를 보여 준다(실제 OpenAI 호출, 요금이 든다).
-v를 붙이면 회신 초안과 검토 이력까지 모두 출력한다. 서류가 딸린 문의는 가상 사례(sample_case.json)를 쓴다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from app.core.agent import Inquiry, Store, handle
from app.core.rules.models import CheckInput

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"


def sample_case() -> CheckInput:
    data = json.loads((FIXTURES / "sample_case.json").read_text(encoding="utf-8"))
    data.pop("_comment", None)
    return CheckInput.from_dict(data)


def main() -> None:
    verbose = "-v" in sys.argv
    rows = [json.loads(line) for line in (FIXTURES / "inquiries.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    embed_query = None
    try:
        from app.core.rag.embedding import make_embed_query
        embed_query = make_embed_query()
    except (RuntimeError, ImportError):
        print("OPENAI_API_KEY가 없어 규칙만으로 처리합니다.\n")
    store, right_category, right_route = Store(), 0, 0
    for row in rows:
        ticket = handle(Inquiry(row["text"], sample_case() if row["case"] else None, "가상 사례" if row["case"] else None),
                        embed_query=embed_query)
        store.save(ticket)
        ok_c, ok_r = ticket.category == row["category"], ticket.route == row["route"]
        right_category += ok_c
        right_route += ok_r
        if verbose:
            print(ticket.to_markdown(), "\n")
        else:
            mark = "  " if ok_c and ok_r else "!!"
            print(f"{mark} [{ticket.category} ({ticket.category_by}) → {ticket.route}] {row['text']}")
            if not (ok_c and ok_r):
                print(f"     기대: {row['category']} → {row['route']} / 사유: {ticket.category_reason} / {ticket.route_reasons}")
    print(f"\n분류가 기대와 같은 문의 {right_category}/{len(rows)}, 배정이 기대와 같은 문의 {right_route}/{len(rows)}")
    print("운영 현황:", json.dumps(store.summary(), ensure_ascii=False))
    print("지식베이스 보완 후보:", store.knowledge_gaps())


if __name__ == "__main__":
    main()
