"""규칙 엔진 입력 형식.

OCR·LLM 추출(계약서, 등기부)과 공공데이터 조회(건축물대장, 중개사무소, 시세, 공시가격)는 이 형식으로 값을 채워 넘긴다.
규칙 엔진은 여기에 담긴 값만 보고 판정한다. 값을 모르면 None으로 두면 되고, 그 규칙은 '확인 불가'가 된다.
금액은 모두 원 단위 정수, 날짜는 datetime.date(JSON에서는 "2026-03-02" 꼴 문자열)다.
JSON으로 주고받을 때는 CheckInput.from_dict()를 쓴다(예: tests/fixtures/sample_case.json).
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from datetime import date
from typing import Any, get_args, get_origin, get_type_hints


@dataclass
class Address:
    road: str | None = None     # 도로명주소. 예: 경기도 성남시 분당구 야탑로 81
    lot: str | None = None      # 지번 주소. 예: 경기도 성남시 분당구 야탑동 123-4
    dong: str | None = None     # 동. 예: 101동 (없으면 None)
    ho: str | None = None       # 호. 예: 302호 (단독·다가구처럼 호가 없으면 None)


@dataclass
class BrokerOnContract:
    """계약서에 적힌 중개사무소."""
    registration_no: str | None = None   # 등록번호
    office_name: str | None = None       # 사무소 명칭(상호)
    representative: str | None = None    # 대표


@dataclass
class Contract:
    landlords: list[str] = field(default_factory=list)   # 임대인 이름(공동임대인이면 모두)
    address: Address = field(default_factory=Address)
    deposit: int | None = None            # 보증금
    monthly_rent: int | None = None       # 월세(차임). 전세면 0
    maintenance_fee: int | None = None    # 관리비(월). 계약서에 안 적혀 있으면 None, "없음"이면 0
    maintenance_fee_noted: bool = False   # 금액 대신 항목·산정방식으로 적혀 있으면 True
    balance_date: date | None = None      # 잔금 지급일
    start_date: date | None = None        # 임대차 시작일
    end_date: date | None = None          # 임대차 종료일
    special_terms: list[str] | None = None   # 특약 문장들. 특약란을 읽지 못했으면 None, 읽었는데 없으면 []
    signed_by_agent: bool = False         # 임대인 본인이 아니라 대리인이 계약하는 경우
    direct_deal: bool = False             # 중개사 없이 직거래
    broker: BrokerOnContract | None = None
    terms_section_reviewed: bool = True  # 목적물 주소만 읽은 부분 판독이면 False


@dataclass
class Owner:
    name: str
    share: str | None = None    # 지분. 예: 2분의 1 (단독소유면 None)


@dataclass
class RegistryEntry:
    """등기부 갑구·을구의 등기 한 건. 소유권이전·보존은 넣지 않아도 된다(소유자는 Registry.owners)."""
    section: str                    # "갑구" 또는 "을구"
    kind: str                       # 등기목적 그대로. 예: 근저당권설정, 가압류, 임의경매개시결정, 신탁, 전세권설정
    received: date | None = None    # 접수일
    amount: int | None = None       # 채권최고액 / 전세금 / 임차보증금 / 청구금액
    holder: str | None = None       # 권리자
    cancelled: bool = False         # 말소된 등기면 True(줄이 그어진 것)
    rank: str | None = None         # 순위번호


@dataclass
class Registry:
    owners: list[Owner] = field(default_factory=list)   # 현재 소유자(갑구의 마지막 소유권 등기)
    address: Address = field(default_factory=Address)
    entries: list[RegistryEntry] = field(default_factory=list)
    issued: date | None = None      # 열람·발급일


@dataclass
class BuildingLedger:
    address: Address = field(default_factory=Address)
    main_use: str | None = None     # 주용도. 예: 공동주택(아파트), 다가구주택, 제2종근린생활시설, 업무시설(오피스텔)
    violation: bool | None = None   # 위반건축물 표시 여부. 모르면 None


@dataclass
class BrokerLookup:
    """중개사무소 조회 결과(공공데이터). 조회 자체를 못 했으면 CheckInput.broker_lookup을 None으로 둔다."""
    found: bool                          # 등록번호로 조회되는지
    office_name: str | None = None
    representative: str | None = None
    status: str | None = None            # 예: 영업중, 휴업, 폐업, 업무정지


@dataclass
class Listing:
    """매물 광고 내용(사용자가 입력)."""
    deposit: int | None = None
    monthly_rent: int | None = None
    maintenance_fee: int | None = None


@dataclass
class CheckInput:
    contract: Contract | None = None
    registry: Registry | None = None
    ledger: BuildingLedger | None = None
    broker_lookup: BrokerLookup | None = None
    market_price: int | None = None        # 추정 시세(원). 실거래가에서 구한 값
    market_price_basis: str | None = None  # 시세를 어떻게 구했는지. 예: 같은 단지 같은 면적 최근 6개월 실거래 3건 중앙값
    official_price: int | None = None      # 공시가격(원)
    listing: Listing | None = None
    today: date | None = None              # 점검 기준일(안 주면 오늘)
    registry_title_address: Address | None = None  # 표제부만 제출한 등기부. 갑구·을구 판독과 구분한다.

    @classmethod
    def from_dict(cls, data: dict) -> "CheckInput":
        return _build(cls, data)


def _build(tp: Any, value: Any) -> Any:
    """JSON에서 읽은 dict·list·문자열을 dataclass와 date로 바꾼다. 모르는 키가 있으면 오류를 낸다(오타 방지)."""
    if value is None:
        return None
    args = [a for a in get_args(tp) if a is not type(None)]
    if get_origin(tp) is list:
        return [_build(args[0], v) for v in value]
    if args and get_origin(tp) is not list:        # X | None
        return _build(args[0], value)
    if tp is date:
        return value if isinstance(value, date) else date.fromisoformat(value)
    if is_dataclass(tp):
        hints = get_type_hints(tp)
        unknown = set(value) - {f.name for f in fields(tp)}
        if unknown:
            raise ValueError(f"{tp.__name__}: 모르는 항목 {sorted(unknown)}")
        return tp(**{k: _build(hints[k], v) for k, v in value.items()})
    return value
