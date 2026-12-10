"""규칙 판정 결과. 서비스 원칙: 결과는 네 가지 말로만 표현하고 '안전/위험'을 단정하지 않는다."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Status(str, Enum):
    CHECK = "확인 필요"      # 계약 전에 꼭 확인해야 할 것이 있다
    UNKNOWN = "확인 불가"    # 자료가 없어 판정하지 못했다
    NOTE = "참고"            # 알아 두면 좋은 정보
    OK = "이상 없음"         # 받은 자료에서는 문제를 찾지 못했다


ORDER = [Status.CHECK, Status.UNKNOWN, Status.NOTE, Status.OK]   # 화면에 보여 줄 순서

TITLES = {
    "R1": "임대인 = 등기부 소유자",
    "R2": "주소 일치",
    "R3": "선순위 채권 비율",
    "R4": "갑구 권리 제한",
    "R5": "주거용 건물 여부",
    "R6": "중개사무소 등록",
    "R7": "최우선변제 대상 여부",
    "R8": "보증보험 가입 가능성",
    "R9": "매물 광고 vs 계약서",
    "R10": "필수 항목·특약 누락",
}


@dataclass
class Finding:
    rule_id: str
    status: Status
    summary: str                                        # 한 문장 결과. 코드가 틀에 맞춰 만든다(LLM이 쓰지 않는다)
    details: list[str] = field(default_factory=list)    # 근거가 된 값, 함께 알릴 점
    values: dict = field(default_factory=dict)          # 계산에 쓴 숫자(화면 표·설명 생성용)
    missing: list[str] = field(default_factory=list)    # 없어서 보지 못한 자료

    @property
    def title(self) -> str:
        return TITLES[self.rule_id]


def won(amount: int) -> str:
    """금액을 읽기 쉽게. 예: 145000000 → 1억 4,500만원"""
    eok, rest = divmod(amount, 100_000_000)
    man, small = divmod(rest, 10_000)
    parts = ([f"{eok:,}억"] if eok else []) + ([f"{man:,}만"] if man else [])
    if small or not parts:
        return f"{amount:,}원"
    return " ".join(parts) + "원"
