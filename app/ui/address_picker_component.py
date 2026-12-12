"""사용자가 요청한 주소만 카카오 우편번호 검색창에 전달한다."""

from pathlib import Path

from streamlit.components.v1 import declare_component


_picker = declare_component("live_postcode_picker", path=str(Path(__file__).with_name("address_picker")))


def pick_address(keyword: str, key: str):
    """현재 검색어에 대해 브라우저에서 선택한 주소를 반환한다."""
    keyword = keyword.strip()
    if not keyword or len(keyword) > 150:
        return None
    selection = _picker(keyword=keyword, key=key, default=None)
    if not isinstance(selection, dict) or selection.get("keyword") != keyword:
        return None
    fields = ("keyword", "roadAddress", "jibunAddress", "bcode")
    if all(isinstance(selection.get(k), str) and 0 < len(selection[k]) <= 250 for k in fields):
        return {k: selection[k] for k in fields}
    return None
