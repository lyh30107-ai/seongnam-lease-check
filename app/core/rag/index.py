"""조각과 색인을 메모리에 올린다. 조각이 수백 개라 벡터 DB 없이 충분하다."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml
from kiwipiepy import Kiwi
from rank_bm25 import BM25Okapi

from app.core.rag.embedding import EMBEDDING_DIM
from app.core.rag.schema import Chunk, read_jsonl

KB_DIR = Path(__file__).resolve().parents[2] / "data" / "knowledge"

# 검색에 쓰는 형태소: 명사, 동사·형용사 어간, 어근, 접두사, 영문, 숫자
KEEP_TAGS = ("NNG", "NNP", "VV", "VA", "XR", "XPN", "SL", "SN")


class Tokenizer:
    def __init__(self):
        self.kiwi = Kiwi()

    def __call__(self, text: str) -> list[str]:
        return [t.form.lower() for t in self.kiwi.tokenize(text) if t.tag.startswith(KEEP_TAGS)]


class KnowledgeBase:
    def __init__(self, kb_dir: Path = KB_DIR):
        self.chunks: list[Chunk] = []
        for path in sorted((kb_dir / "chunks").glob("*.jsonl")):
            self.chunks.extend(read_jsonl(path))
        self.by_id = {c.id: c for c in self.chunks}
        if len(self.by_id) != len(self.chunks):
            raise ValueError("조각 id가 중복되었습니다")

        links = yaml.safe_load((kb_dir / "rule_links.yaml").read_text(encoding="utf-8"))
        # rules / blind_spots / housing_types 묶음을 한 표로 합친다. 키는 묶음끼리 겹치지 않아야 한다
        self.rule_links: dict[str, list[str]] = {}
        for section in links.values():
            overlap = self.rule_links.keys() & section.keys()
            if overlap:
                raise ValueError(f"rule_links.yaml: 키가 겹칩니다 {sorted(overlap)}")
            self.rule_links.update(section)

        self.tokenize = Tokenizer()
        tokenized = [self.tokenize(c.indexed_text) for c in self.chunks]
        self.token_sets = [set(tokens) for tokens in tokenized]
        # 별칭(사용자가 쓰는 말)마다의 낱말 묶음. 질문이 별칭 하나를 통째로 담고 있으면 그 조각을 앞세운다
        self.alias_sets = [[frozenset(self.tokenize(a)) for a in c.aliases] for c in self.chunks]
        self.bm25 = BM25Okapi(tokenized)
        self.max_idf = max(self.bm25.idf.values())

        # 임베딩은 build_index.py로 만든 파일이 있고 조각 목록과 맞을 때만 쓴다
        self.embeddings: np.ndarray | None = None
        emb_path, ids_path = kb_dir / "embeddings.npy", kb_dir / "embedding_ids.json"
        if emb_path.exists() and ids_path.exists():
            ids = json.loads(ids_path.read_text(encoding="utf-8"))
            if ids == [c.id for c in self.chunks]:
                matrix = np.load(emb_path)
                # 다른 임베딩 모델로 만든 파일(벡터 길이가 다름)은 질문 벡터와 비교할 수 없으므로 쓰지 않는다
                if matrix.ndim == 2 and matrix.shape[1] == EMBEDDING_DIM:
                    self.embeddings = matrix


@lru_cache(maxsize=1)
def get_kb() -> KnowledgeBase:
    return KnowledgeBase()
