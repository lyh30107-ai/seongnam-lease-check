"""R7 소액임차인 기준표 조회 검증. 실행: pytest tests/test_small_deposit.py"""
from datetime import date
from pathlib import Path

import pytest

from app.core.rules.small_deposit import seongnam_standard


def test_no_mortgage_means_current_standard():
    now = seongnam_standard(None)
    assert (now.tenant_max, now.priority, now.is_current) == (145_000_000, 48_000_000, True)
    assert now.decree == "대통령령 제33254호" and now.house_value_cap == 0.5


@pytest.mark.parametrize("mortgage_date, tenant_max, priority", [
    (date(2023, 2, 21), 145_000_000, 48_000_000),   # 시행일 당일 취득은 새 기준
    (date(2023, 2, 20), 130_000_000, 43_000_000),   # 하루 전은 종전 기준
    (date(2019, 7, 1), 100_000_000, 34_000_000),
    (date(2015, 6, 1), 80_000_000, 27_000_000),
    (date(2012, 3, 3), 65_000_000, 22_000_000),
    (date(2005, 1, 1), 40_000_000, 16_000_000),
    (date(2001, 9, 14), 20_000_000, 8_000_000),     # 과밀억제권역 구분이 생기기 전: '기타의 지역'
])
def test_standard_follows_the_mortgage_date(mortgage_date, tenant_max, priority):
    standard = seongnam_standard(mortgage_date)
    assert (standard.tenant_max, standard.priority) == (tenant_max, priority)
    assert standard.start <= mortgage_date and (standard.end is None or mortgage_date < standard.end)


def test_before_the_scheme_and_unclear_transition():
    assert seongnam_standard(date(1984, 6, 13)) is None
    assert seongnam_standard(date(1989, 1, 1)).transition_unclear      # 1990.2.19. 개정 부칙에 경과조치가 없다
    assert not seongnam_standard(date(2015, 6, 1)).transition_unclear


@pytest.mark.skipif(not Path("app/data/knowledge/raw/07_주택임대차보호법_시행령_연혁_부칙.pdf").exists(),
                    reason="원본 PDF는 저장소에 올리지 않는다")
def test_table_matches_the_source_pdf():
    from scripts.kb.verify_small_deposit import main
    assert main() == 0
