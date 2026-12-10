"""조각 → 임베딩 파일. OPENAI_API_KEY가 필요하다.

실행: python -m scripts.kb.build_index
조각을 다시 만들면 이 스크립트도 다시 돌려야 한다(조각 목록이 다르면 임베딩을 쓰지 않는다).
"""
from __future__ import annotations

import json

import numpy as np
from app.core.rag.embedding import embed, openai_client
from app.core.rag.index import KB_DIR, KnowledgeBase


def main() -> None:
    kb = KnowledgeBase()
    matrix = embed(openai_client(), [c.indexed_text for c in kb.chunks])
    np.save(KB_DIR / "embeddings.npy", matrix)
    (KB_DIR / "embedding_ids.json").write_text(json.dumps([c.id for c in kb.chunks]), encoding="utf-8")
    print(f"임베딩 {matrix.shape[0]}개 x {matrix.shape[1]}차원 저장")


if __name__ == "__main__":
    main()
