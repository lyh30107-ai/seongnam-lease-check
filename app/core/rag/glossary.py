"""용어 사전(app/data/reference/glossary.yaml) 읽기. 화면의 낱말 풀이(툴팁)와 점검 결과 설명에 쓴다."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

TABLE = Path(__file__).resolve().parents[2] / "data" / "reference" / "glossary.yaml"


@dataclass(frozen=True)
class Term:
    key: str
    term: str
    plain: str                 # 서비스가 쓴 쉬운 풀이
    basis: tuple[str, ...]     # 근거 조각 id
    aka: tuple[str, ...] = ()
    defined: bool = True       # False면 받은 문서에 뜻풀이가 없는 용어

    @property
    def chunk_id(self) -> str:
        return f"term-{self.key}"

    @property
    def names(self) -> tuple[str, ...]:
        """글에서 이 용어를 찾을 때 쓰는 말. '압류·가압류', '등기사항증명서(등기부등본)'은 낱말별로 나눈다."""
        base = self.term.replace("(", "·").replace(")", "").split("·")
        return tuple(dict.fromkeys(n.strip() for n in (*base, *self.aka) if len(n.strip()) >= 2))


@lru_cache(maxsize=1)
def all_terms() -> tuple[Term, ...]:
    data = yaml.safe_load(TABLE.read_text(encoding="utf-8"))
    return tuple(Term(key=t["key"], term=t["term"], plain=t["plain"], basis=tuple(t["basis"]),
                      aka=tuple(t.get("aka", [])), defined=t.get("defined", True)) for t in data["terms"])


def lookup(word: str) -> Term | None:
    """낱말 하나로 용어를 찾는다. 예: lookup('근저당') → 근저당권"""
    word = word.strip()
    for term in all_terms():
        if word == term.term or word in term.names:
            return term
    return None


def terms_in(text: str) -> list[Term]:
    """글에 나온 용어를 나온 순서대로. 점검 결과 문장 아래에 풀이를 붙일 때 쓴다."""
    found = []
    for term in all_terms():
        positions = [text.find(n) for n in term.names if n in text]
        if positions:
            found.append((min(positions), term))
    return [term for _, term in sorted(found, key=lambda x: x[0])]
