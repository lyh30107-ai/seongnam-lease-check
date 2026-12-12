import pytest

from app.core.lookups import LookupError
from app.core.postcode import selected_address


KEYWORD = "경기도 성남시 분당구 서판교로 29"
RESULT = {
    "keyword": KEYWORD,
    "roadAddress": "경기 성남시 분당구 서판교로 29 (판교동, 판교원마을)",
    "jibunAddress": "경기 성남시 분당구 판교동 585",
    "bcode": "4113510800",
}


def test_explicit_selection_uses_only_road_lot_and_legal_code():
    match = selected_address(dict(RESULT, buildingCode="untrusted", pnu="forged",
                                  buildingName="untrusted", autoJibunAddress="판교동 51"), KEYWORD)
    assert match.road == KEYWORD and match.lot == "경기도 성남시 분당구 판교동 585"
    assert not match.name and match.ledger_args() == ("41135", "10800", "0", "585", "0")
    short = "서판교로 29"
    mountain = selected_address(dict(RESULT, keyword=short, jibunAddress="경기 성남시 분당구 판교동 산 7-2"), short)
    assert mountain.ledger_args() == ("41135", "10800", "1", "7", "2")


@pytest.mark.parametrize("overrides", [
    {"keyword": "이전 검색어"}, {"roadAddress": "경기 성남시 분당구 서판교로 291"},
    {"roadAddress": "경기 성남시 분당구 서판교로 29-1"}, {"roadAddress": "서판교로 29"},
    {"jibunAddress": "", "autoJibunAddress": RESULT["jibunAddress"]},
    {"jibunAddress": "경기 성남시 분당구 판교동 585 외 1필지"},
    {"jibunAddress": "경기 성남시 중원구 판교동 585"},
    {"bcode": "4113310800"}, {"bcode": "1100010800"}, {"bcode": "4113500000"},
    {"bcode": "4113510800\n"}, {"bcode": 4113510800},
])
def test_rejects_unbound_incomplete_or_conflicting_selection(overrides):
    with pytest.raises(LookupError):
        selected_address(dict(RESULT, **overrides), KEYWORD)


@pytest.mark.parametrize("query", ["서울 서판교로 29", "경기 성남시 중원구 서판교로 29",
                                    "성남시 분당구 다른로29", "서판교로 29-2", "판교동 585-1", "판교동 산 585"])
def test_query_region_and_street_are_not_silently_changed(query):
    with pytest.raises(LookupError):
        selected_address(dict(RESULT, keyword=query), query)
