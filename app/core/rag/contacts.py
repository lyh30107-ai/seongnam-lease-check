"""상담 창구 표(app/data/reference/contacts.yaml) 읽기.

챗봇이 근거를 못 찾았을 때 안내할 곳과, 주제별로 안내할 곳을 꺼낸다.
번호는 LLM이 쓰게 하지 않고 이 표에서만 가져온다(지어낸 전화번호가 화면에 나가지 않게).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

TABLE = Path(__file__).resolve().parents[2] / "data" / "reference" / "contacts.yaml"


@dataclass(frozen=True)
class Contact:
    id: str
    name: str
    when: str
    source: str
    verified: str                       # document / web
    topics: tuple[str, ...] = field(default=())
    fallback: bool = False
    phone: str | None = None
    url: str | None = None
    address: str | None = None

    @property
    def line(self) -> str:
        """화면에 보일 한 줄. 예: 전세피해 지원센터 ☎1533-8119"""
        parts = [self.name]
        if self.phone:
            parts.append(f"☎{self.phone}")
        if self.url:
            parts.append(self.url)
        return " ".join(parts)


@lru_cache(maxsize=1)
def all_contacts() -> tuple[Contact, ...]:
    data = yaml.safe_load(TABLE.read_text(encoding="utf-8"))
    return tuple(Contact(**{**c, "topics": tuple(c.get("topics", [])), "phone": str(c["phone"]) if c.get("phone") else None})
                 for c in data["contacts"])


def fallback_contacts() -> list[Contact]:
    """근거를 찾지 못했을 때 기본으로 안내하는 곳."""
    return [c for c in all_contacts() if c.fallback]


def contacts_for(*topics: str, include_web: bool = True) -> list[Contact]:
    """주제에 맞는 창구. include_web=False면 받은 문서에서 확인한 곳만."""
    wanted = set(topics)
    return [c for c in all_contacts() if wanted & set(c.topics) and (include_web or c.verified == "document")]
