"""성남시 도로명주소 자료에서 정확히 일치하는 필지 후보를 찾는다."""
import csv
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple


_INDEX_PATH = Path(__file__).resolve().parents[1] / "data" / "addresses" / "seongnam.tsv"
_CITY = "경기도 성남시 "
_DISTRICTS = {"수정구": "41131", "중원구": "41133", "분당구": "41135"}


class IndexedAddress(NamedTuple):
    road: str
    lot: str
    code: str
    lot_type: str
    main_no: str
    sub_no: str


@lru_cache(maxsize=1)
def _load_index(path):
    by_street = defaultdict(list)
    with path.open(encoding="utf-8", newline="") as source:
        rows = csv.DictReader(source, delimiter="\t")
        if rows.fieldnames != ["road", "lot", "pnu"]:
            raise ValueError("성남시 주소 자료의 열을 확인해 주세요.")
        for row in rows:
            road, lot, pnu = row["road"], row["lot"], row["pnu"]
            district, _, street = road.removeprefix(_CITY).partition(" ")
            if (not road.startswith(_CITY) or district not in _DISTRICTS or not street
                    or not lot or not pnu or not re.fullmatch(r"[0-9]{10}[12][0-9]{8}", pnu)
                    or not pnu.startswith(_DISTRICTS[district]) or pnu[11:15] == "0000"):
                raise ValueError(f"성남시 주소 자료의 {rows.line_num}번째 줄을 확인해 주세요.")
            address = IndexedAddress(road, lot, pnu[:10], "1" if pnu[10] == "2" else "0",
                                     str(int(pnu[11:15])), str(int(pnu[15:19])))
            by_street[street].append(address)
    return by_street


def find_addresses(keyword: str, *, seongnam_scope: bool = False) -> list[IndexedAddress]:
    """도로명과 건물번호를 온전히 비교하고, 같은 주소의 서로 다른 필지는 모두 반환한다."""
    query = " ".join(unicodedata.normalize("NFC", keyword).split())
    for prefix in (_CITY, "경기 성남시 ", "성남시 "):
        if query.startswith(prefix):
            query = query[len(prefix):]
            break
    else:
        if not seongnam_scope:
            return []

    first, _, rest = query.partition(" ")
    district = first if first in _DISTRICTS else None
    street = rest if district else query
    matches = _load_index(_INDEX_PATH).get(street, ())
    if district:
        matches = [row for row in matches if row.road.startswith(f"{_CITY}{district} ")]
    return sorted(set(matches))
