"""검색 경로 두 가지.

by_rules(): 설명 모듈(F5)용. 규칙 id로 근거 조각을 그대로 꺼낸다.
search():   챗봇(F6)용. 키워드(BM25), 별칭 일치, 임베딩 순위를 합친다.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Callable

import numpy as np

from app.core.rag.index import KnowledgeBase, get_kb
from app.core.rag.schema import Chunk

CANDIDATES = 20          # 검색 방식별 후보 수
RRF_K = 60               # 순위 합산 상수
KIND_WEIGHT = {"부칙": 0.8}
TIER_WEIGHT = {"법령": 1.0, "가이드": 1.0, "사례": 0.85}
# 아래 두 기준 미만이면 "자료에서 찾지 못했다"로 처리한다. tests/rag_eval 결과로 조정한다.
MIN_COVERAGE = 0.45      # 임베딩이 없을 때: 질문 낱말 중 상위 조각 하나에 나온 비율(희귀한 낱말일수록 크게 센다)
COVERAGE_TOP = 3         # 키워드 순위 상위 몇 개 중 가장 잘 덮는 조각으로 볼지
# 임베딩이 있을 때는 둘 중 하나만 넘으면 통과시킨다. 실제 질문으로 재 보니 낱말 겹침도 유사도도 혼자서는
# "답할 수 있는 질문"과 "범위 밖 질문"을 깔끔히 가르지 못했다(2026-12 측정, text-embedding-3-large: 범위 밖 최고 유사도 0.46, 답할 수 있는 질문 최저 0.30).
# 그래서 여기서는 뚜렷이 무관한 질문만 걸러 모델 호출을 아끼고, 애매한 질문은 답변 모델이 자료를 보고 "찾지 못함"으로 거절하게 한다.
MIN_COVERAGE_WITH_EMBEDDING = 0.40
MIN_COSINE = 0.40

EmbedQuery = Callable[[str], np.ndarray]


@dataclass
class SearchResult:
    chunks: list[Chunk]
    found: bool
    coverage: float
    top_cosine: float | None


def by_rules(rule_ids: list[str], kb: KnowledgeBase | None = None) -> dict[str, list[Chunk]]:
    kb = kb or get_kb()
    return {rid: [kb.by_id[cid] for cid in kb.rule_links.get(rid, [])] for rid in rule_ids}


def search(query: str, k: int = 4, embed_query: EmbedQuery | None = None,
           kb: KnowledgeBase | None = None) -> SearchResult:
    kb = kb or get_kb()
    rankings: list[list[int]] = []

    tokens = kb.tokenize(query)
    bm25_scores = kb.bm25.get_scores(tokens)
    rankings.append([i for i in np.argsort(-bm25_scores)[:CANDIDATES] if bm25_scores[i] > 0])
    coverage = max((_coverage(tokens, i, kb) for i in rankings[0][:COVERAGE_TOP]), default=0.0)

    # 별칭 순위: 질문이 어떤 조각의 별칭을 통째로 담고 있으면(예: "전월세 신고") 그 조각을 한 번 더 센다
    asked = set(tokens)
    alias_scores = {}
    for i, alias_sets in enumerate(kb.alias_sets):
        hits = [sum(kb.bm25.idf.get(t, 0.0) for t in alias) for alias in alias_sets if len(alias) >= 2 and alias <= asked]
        if hits:
            alias_scores[i] = max(hits)
    if alias_scores:
        rankings.append(sorted(alias_scores, key=lambda i: (-alias_scores[i], -bm25_scores[i])))

    top_cosine = None
    if embed_query is not None and kb.embeddings is not None:
        q = embed_query(query)
        cosine = kb.embeddings @ (q / np.linalg.norm(q))
        top_cosine = float(cosine.max())
        rankings.append(list(np.argsort(-cosine)[:CANDIDATES]))

    fused: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, i in enumerate(ranking):
            fused[i] += 1.0 / (RRF_K + rank)
    for i in fused:
        chunk = kb.chunks[i]
        fused[i] *= TIER_WEIGHT[chunk.tier] * KIND_WEIGHT.get(chunk.kind, 1.0)

    best = sorted(fused, key=fused.get, reverse=True)[:k]
    if top_cosine is None:
        found = coverage >= MIN_COVERAGE
    else:
        found = coverage >= MIN_COVERAGE_WITH_EMBEDDING or top_cosine >= MIN_COSINE
    if not found:
        return SearchResult([], False, coverage, top_cosine)
    return SearchResult([kb.chunks[i] for i in best], bool(best), coverage, top_cosine)


def _coverage(tokens: list[str], top_index: int, kb: KnowledgeBase) -> float:
    """질문 낱말의 IDF 합 중 이 조각에 실제로 나온 낱말의 몫. 지식베이스에 없는 낱말은 가장 희귀한 것으로 센다."""
    weights = {t: kb.bm25.idf.get(t, kb.max_idf) for t in set(tokens)}
    total = sum(weights.values())
    matched = sum(w for t, w in weights.items() if t in kb.token_sets[top_index])
    return matched / total if total else 0.0
