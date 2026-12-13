"""OpenAI 임베딩. 색인 만들기(scripts/kb/build_index.py)와 질문 임베딩이 같은 모델을 쓰도록 한곳에 둔다."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

EMBEDDING_MODEL = "text-embedding-3-large"
EMBEDDING_DIM = 3072     # 이 모델이 내는 벡터 길이. 저장된 임베딩 파일이 다른 모델로 만든 것인지 가려내는 데 쓴다
BATCH = 100
ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


def openai_client():
    """OpenAI 클라이언트. 키는 환경변수 OPENAI_API_KEY 또는 프로젝트 루트의 .env(깃에 올리지 않음)에서 읽는다."""
    if os.environ.get("LEASE_OFFLINE") == "1":
        raise RuntimeError("로컬 검증 모드에서는 OpenAI 연결을 사용하지 않습니다.")
    if not os.environ.get("OPENAI_API_KEY") and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and name and not name.startswith("#"):
                os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))
    if not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY가 없습니다. 프로젝트 루트의 .env 파일에 OPENAI_API_KEY=... 한 줄을 넣으세요(.env.example 참고).")
    from openai import OpenAI
    return OpenAI()


def embed(client, texts: list[str]) -> np.ndarray:
    """글 목록 → 길이 1로 맞춘 벡터 행렬."""
    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH):
        response = client.embeddings.create(model=EMBEDDING_MODEL, input=texts[start:start + BATCH])
        vectors.extend(item.embedding for item in response.data)
    matrix = np.asarray(vectors, dtype=np.float32)
    return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)


def make_embed_query(client=None):
    """retrieve.search(embed_query=...)와 answer.answer(embed_query=...)에 넘길 함수를 만든다."""
    client = client or openai_client()
    return lambda query: embed(client, [query])[0]
