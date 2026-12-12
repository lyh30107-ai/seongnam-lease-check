import pytest

from app.core import address_index


@pytest.fixture
def address_file(tmp_path, monkeypatch):
    path = tmp_path / "seongnam.tsv"
    header = "road\tlot\tpnu\n"
    first = "경기도 성남시 분당구 견본로 29\t경기도 성남시 분당구 판교동 585\t4113510800105850000\n"
    second = "경기도 성남시 분당구 견본로 29\t경기도 성남시 분당구 판교동 산 7-2\t4113510800200070002\n"
    other_district = "경기도 성남시 수정구 견본로 29\t경기도 성남시 수정구 견본동 1\t4113110100100010000\n"
    longer = "경기도 성남시 분당구 견본로 291\t경기도 성남시 분당구 판교동 200\t4113510800102000000\n"
    path.write_text(header + first + first + second + other_district + longer, encoding="utf-8")
    monkeypatch.setattr(address_index, "_INDEX_PATH", path)
    return path


def test_exact_number_district_and_distinct_parcels(address_file):
    found = address_index.find_addresses("경기도   성남시 분당구 견본로 29")
    assert len(found) == 2
    assert {(r.code, r.lot_type, r.main_no, r.sub_no) for r in found} == {
        ("4113510800", "0", "585", "0"), ("4113510800", "1", "7", "2")}
    longer, = address_index.find_addresses("성남시 분당구 견본로 291")
    assert longer.main_no == "200"
    assert address_index.find_addresses("성남시 분당구 견본로 2") == []
    assert address_index.find_addresses("성남시 분당구 견본로 29-1") == []
    assert address_index.find_addresses("성남시 중원구 견본로 29") == []


def test_abbreviated_search_requires_local_scope_and_returns_all_districts(address_file):
    assert address_index.find_addresses("견본로 29") == []
    assert address_index.find_addresses("분당구 견본로 29") == []
    scoped = address_index.find_addresses("견본로 29", seongnam_scope=True)
    assert len(scoped) == 3
    assert address_index.find_addresses("경기 성남시 견본로 29") == scoped
    assert len(address_index.find_addresses("분당구 견본로 29", seongnam_scope=True)) == 2
    for other in ("경기도 용인시 견본로 29", "서울특별시 견본로 29", "강원도 성남시 견본로 29"):
        assert address_index.find_addresses(other, seongnam_scope=True) == []


def test_malformed_pnu_does_not_create_a_candidate(address_file):
    with address_file.open("a", encoding="utf-8") as source:
        source.write("경기도 성남시 분당구 견본로 3\t경기도 성남시 분당구 판교동 3\tinvalid\n")
    with pytest.raises(ValueError, match="번째 줄"):
        address_index.find_addresses("경기도 성남시 분당구 견본로 3")


def test_packaged_data_resolves_pangyo_sample():
    qualified = address_index.find_addresses("경기도 성남시 분당구 서판교로 29")
    assert qualified == [("경기도 성남시 분당구 서판교로 29", "경기도 성남시 분당구 판교동 585",
                          "4113510800", "0", "585", "0")]
    assert address_index.find_addresses("서판교로 29", seongnam_scope=True) == qualified
