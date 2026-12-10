"""지식베이스 조각(Chunk) 정의. 오프라인 빌드와 앱 실행 양쪽에서 같이 쓴다."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

TIERS = ("법령", "가이드", "사례")   # 검색 결과에서 앞쪽일수록 우선한다


@dataclass
class Chunk:
    id: str                    # 예: law-act-8, checklist-03
    doc_id: str                # registry.yaml의 문서 id
    tier: str                  # TIERS 중 하나
    kind: str                  # 조문, 부칙, 체크리스트, 특약예시, 권역표 ...
    source: str                # 화면에 보일 문서 이름
    locator: str               # 문서 안 위치. 예: 제8조, 계약 전 · 선순위 권리관계
    title: str
    text: str                  # LLM에 넘기고 인용으로 보여줄 원문
    search_text: str = ""      # 검색용 글. 비어 있으면 text를 쓴다
    aliases: list[str] = field(default_factory=list)   # 사용자가 쓰는 말
    stage: str | None = None   # 계약 전 / 계약 체결 시 / 계약 체결 후 / 잔금 및 이사 후
    effective_date: str | None = None
    date_label: str = "시행"   # effective_date가 무슨 날짜인지: 시행 / 개정 / 판본 / 조회
    url: str | None = None
    note: str | None = None    # 이용조건, 판본 등

    def __post_init__(self):
        if self.tier not in TIERS:
            raise ValueError(f"{self.id}: tier는 {TIERS} 중 하나여야 합니다 ({self.tier!r})")
        if not self.text.strip():
            raise ValueError(f"{self.id}: text가 비어 있습니다")

    @property
    def indexed_text(self) -> str:
        return " ".join([self.title, self.search_text or self.text, *self.aliases])

    @property
    def citation(self) -> str:
        """화면 출처 표기. LLM이 쓴 글이 아니라 메타데이터로 만든다."""
        label = f"{self.source} {self.locator}".strip()
        return f"{label} ({self.date_label} {self.effective_date})" if self.effective_date else label


def write_jsonl(path: str | Path, chunks: list[Chunk]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for chunk in chunks:
            f.write(json.dumps(asdict(chunk), ensure_ascii=False) + "\n")


def read_jsonl(path: str | Path) -> list[Chunk]:
    with open(path, encoding="utf-8") as f:
        return [Chunk(**json.loads(line)) for line in f if line.strip()]
