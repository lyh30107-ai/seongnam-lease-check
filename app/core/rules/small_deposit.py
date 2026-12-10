"""R7(최우선변제 대상 여부)이 쓰는 소액임차인 기준. 숫자는 app/data/reference/small_deposit_periods.yaml에만 있다.

기준 금액은 '지금'이 아니라 등기부의 가장 앞선 담보물권(근저당권 등)을 취득한 날의 시행령으로 정해진다.
이 모듈은 그 날짜로 구간을 찾아 줄 뿐이고, 대상 여부 판단과 문구는 규칙 엔진이 한다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

TABLE = Path(__file__).resolve().parents[2] / "data" / "reference" / "small_deposit_periods.yaml"


@dataclass(frozen=True)
class SmallDepositStandard:
    start: date            # 이 기준이 시행된 날
    end: date | None       # 다음 기준 시행일(이 날부터는 다음 기준). 현행이면 None
    decree: str            # 예: 대통령령 제33254호
    region: str            # 원문 지역 구분
    tenant_max: int        # 보증금이 이 금액 이하여야 소액임차인
    priority: int          # 최우선변제 금액 상한
    house_value_cap: float # 주택가액 대비 최우선변제 합계 상한 (1/2)
    transition_unclear: bool = False   # 다음 개정에 경과조치 부칙이 없어 이 구간 적용이 불분명함(1987.12.1.~1990.2.18.)

    @property
    def is_current(self) -> bool:
        return self.end is None


@lru_cache(maxsize=1)
def _table() -> dict:
    data = yaml.safe_load(TABLE.read_text(encoding="utf-8"))
    starts = [p["from"] for p in data["periods"]]
    if starts != sorted(starts):
        raise ValueError("small_deposit_periods.yaml: 구간이 시행일 순서가 아닙니다")
    return data


def seongnam_standard(mortgage_date: date | None) -> SmallDepositStandard | None:
    """성남시 주택에 적용할 소액임차인 기준.

    mortgage_date: 등기부 을구에서 가장 앞선 담보물권 취득일(접수일). 담보물권이 없으면 None → 현행 기준.
    제도 시행(1984-06-14) 전 날짜면 None을 돌려준다(규칙 엔진은 '확인 불가'로 다룬다).
    """
    data = _table()
    periods = data["periods"]
    starts = [date.fromisoformat(p["from"]) for p in periods]
    if mortgage_date is None:
        i = len(periods) - 1
    else:
        earlier = [n for n, start in enumerate(starts) if start <= mortgage_date]
        if not earlier:
            return None
        i = earlier[-1]
    period = periods[i]
    tier = next(t for t in period["tiers"] if t["key"] == period["seongnam"])
    return SmallDepositStandard(
        start=starts[i], end=starts[i + 1] if i + 1 < len(starts) else None,
        decree=period["decree"], region=tier["region"],
        tenant_max=tier["tenant_max"], priority=tier["priority"],
        house_value_cap=data["house_value_cap"],
        transition_unclear=i + 1 < len(periods) and bool(periods[i + 1].get("no_transition_clause")),
    )
