"""Validate a user-selected postcode result before requesting a building ledger."""
import re
import unicodedata

from app.core.lookups import AddressMatch, LookupError


_ROAD = re.compile(r"(?P<area>.+) (?P<street>[가-힣A-Za-z0-9·ㆍ.]+(?:로|길)) (?P<number>(?:지하 ?)?[1-9][0-9]{0,4}(?:-[1-9][0-9]{0,4})?)")
_LOT = re.compile(r"(?P<area>.+) (?P<dong>[가-힣A-Za-z0-9·.]+(?:동|가|리)) (?P<mountain>산 ?)?(?P<main>[1-9][0-9]{0,3})(?:-(?P<sub>[1-9][0-9]{0,3}))?")
_REGION = re.compile(r"[가-힣0-9]+(?:도|시|군|구|읍|면)")
_PROVINCES = {
    "서울": ("서울특별시", "11"), "부산": ("부산광역시", "26"), "대구": ("대구광역시", "27"),
    "인천": ("인천광역시", "28"), "광주": ("광주광역시", "29"), "대전": ("대전광역시", "30"),
    "울산": ("울산광역시", "31"), "세종": ("세종특별자치시", "36"), "경기": ("경기도", "41"),
    "강원": ("강원특별자치도", "51"), "충북": ("충청북도", "43"), "충남": ("충청남도", "44"),
    "전북": ("전북특별자치도", "52"), "전남": ("전라남도", "46"), "경북": ("경상북도", "47"),
    "경남": ("경상남도", "48"), "제주": ("제주특별자치도", "50"),
}
_PROVINCE_CODES = dict(_PROVINCES.values())
_DISTRICTS = {"수정구": "41131", "중원구": "41133", "분당구": "41135"}


def _address(text):
    # Parenthesized building/neighborhood references are not parcel numbers.
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\s*\([^()]*\)\s*$", "", text)
    words = text.split()
    if words and words[0] in _PROVINCES:
        words[0] = _PROVINCES[words[0]][0]
    return " ".join(words)


def selected_address(payload: object, keyword: str) -> AddressMatch:
    if not isinstance(payload, dict) or not isinstance(keyword, str) or not keyword.strip():
        raise LookupError("현재 검색어로 주소를 다시 선택해 주세요.")
    if payload.get("keyword") != keyword or len(keyword) > 200:
        raise LookupError("검색어가 변경되었습니다. 현재 검색어로 주소를 다시 선택해 주세요.")
    for field in ("roadAddress", "jibunAddress", "bcode"):
        value = payload.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > 240:
            raise LookupError("도로명주소와 대응하는 지번이 모두 있는 항목을 선택해 주세요.")
    road, lot = _address(payload["roadAddress"]), _address(payload["jibunAddress"])
    rn, parcel = _ROAD.fullmatch(road), _LOT.fullmatch(lot)
    if not rn or not parcel:
        raise LookupError("선택한 도로명주소 또는 지번의 형식을 확인해 주세요.")
    area = rn["area"].split()
    code = payload["bcode"]
    if (rn["area"] != parcel["area"] or not all(_REGION.fullmatch(w) for w in area)
            or not re.fullmatch(r"[0-9]{10}", code) or code[5:] == "00000"
            or area[0] not in _PROVINCE_CODES or not code.startswith(_PROVINCE_CODES[area[0]])):
        raise LookupError("도로명주소·지번의 지역과 법정동코드를 확인해 주세요.")
    if "성남시" in area and _DISTRICTS.get(area[-1]) != code[:5]:
        raise LookupError("선택한 주소의 성남시 구와 법정동코드가 일치하지 않습니다.")
    query = _address(keyword)
    if any(w not in area for w in query.split() if _REGION.fullmatch(w)):
        raise LookupError("검색한 지역과 선택한 주소의 지역이 다릅니다.")
    road_number = re.search(r"(?<!\S)([가-힣A-Za-z0-9·ㆍ.]+(?:로|길))\s*((?:지하\s*)?[0-9]+(?:-[0-9]+)?)(?![가-힣A-Za-z0-9-])", query)
    if road_number and (road_number[1], road_number[2].replace(" ", "")) != (rn["street"], rn["number"].replace(" ", "")):
        raise LookupError("검색한 도로명·건물번호와 선택한 주소가 다릅니다.")
    queried_lot = re.search(r"(?<!\S)([가-힣A-Za-z0-9·.]+(?:동|가|리))\s+(산\s*)?([0-9]+)(?:-([0-9]+))?$", query)
    if queried_lot and (queried_lot[1], bool(queried_lot[2]), queried_lot[3], queried_lot[4]) != (
            parcel["dong"], bool(parcel["mountain"]), parcel["main"], parcel["sub"]):
        raise LookupError("검색한 지번과 선택한 필지가 다릅니다.")
    return AddressMatch(road, lot, "", code, "1" if parcel["mountain"] else "0",
                        parcel["main"], parcel["sub"] or "0")
