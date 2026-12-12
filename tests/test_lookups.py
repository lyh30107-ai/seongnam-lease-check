import io
import json

import pytest
import requests
from pypdf import PdfWriter

from app.core import lookups


class Reply:
    def __init__(self, data, status=200):
        self.data = data
        self.status_code = status

    def json(self):
        return self.data


OCR_URL = "https://demo.apigw.ntruss.com/custom/v1/sample"
PNG = b"\x89PNG\r\n\x1a\n"
FIELD = {"inferText": "보증금", "inferConfidence": 0.99,
         "boundingPoly": {"vertices": [{"x": 10, "y": 20}, {"x": 30, "y": 20}, {"x": 30, "y": 40}]}}
QUERY = ("41135", "10100", "0", "12", "0")


def test_ocr_request_and_coordinates(monkeypatch):
    def request(method, url, **options):
        message = json.loads(options["data"]["message"])
        assert method == "POST" and url == OCR_URL + "/general"
        assert options["headers"]["X-OCR-SECRET"] == "unit-test"
        assert options["allow_redirects"] is False
        assert message["version"] == "V2" and message["lang"] == "ko"
        assert message["images"] == [{"name": "masked", "format": "png"}]
        assert options["files"]["file"] == ("masked.png", PNG)
        return Reply({"requestId": message["requestId"], "version": "V2",
                      "images": [{"inferResult": "SUCCESS", "fields": [FIELD]}]})
    monkeypatch.setattr(requests, "request", request)
    row, = lookups.recognize(PNG, OCR_URL, "unit-test")
    assert (row["텍스트"], row["쪽"], row["왼쪽"], row["아래"], row["좌표 단위"]) == ("보증금", 1, 10, 40, "픽셀")


def test_saved_tokens_need_no_network(monkeypatch):
    monkeypatch.setattr(requests, "request", lambda *a, **k: pytest.fail("stored tokens performed an HTTP request"))
    token = {"text": "150,000,000원", "confidence": 0.99, "bbox_norm": [0.1, 0.2, 0.3, 0.4]}
    row, = lookups.read_saved_tokens(json.dumps({"pages": [{"page": 2, "tokens": [token]}]}))
    assert row["쪽"] == 2 and row["좌표 단위"] == "정규화" and row["텍스트"] == token["text"]
    for invalid in [b"{", b'{"pages": []}', b'{"pages":[{"page":1,"tokens":null}]}']:
        with pytest.raises(lookups.LookupError):
            lookups.read_saved_tokens(invalid)


def test_ocr_rejects_oversize_pdf_before_sending(monkeypatch):
    monkeypatch.setattr(requests, "request", lambda *a, **k: pytest.fail("overlong document sent"))
    writer = PdfWriter()
    for _ in range(11):
        writer.add_blank_page(width=10, height=10)
    data = io.BytesIO()
    writer.write(data)
    with pytest.raises(lookups.LookupError, match="10쪽"):
        lookups.recognize(data.getvalue(), OCR_URL, "unit-test")


def test_ledger_mapping_and_key_encoding(monkeypatch):
    def request(method, url, **options):
        assert method == "GET" and url == lookups.LEDGER_URL and options["allow_redirects"] is False
        p = options["params"]
        assert (p["serviceKey"], p["bun"], p["ji"], p["_type"], p["pageNo"]) == ("a+b=", "0012", "0000", "json", 1)
        return Reply({"response": {"header": {"resultCode": "00"}, "body": {"totalCount": 2, "items": {"item": [
            {"dongNm": "101동", "platPlc": "가상 지번", "mainPurpsCdNm": "공동주택"},
            {"dongNm": "102동", "newPlatPlc": "가상 도로", "mainPurpsCdNm": "업무시설"}]}}}})
    monkeypatch.setattr(requests, "request", request)
    rows, total = lookups.lookup_ledger("a%2Bb%3D", *QUERY)
    assert total == 2 and rows[0]["주용도"] == "공동주택" and rows[1]["동"] == "102동"


@pytest.mark.parametrize("code,total", [("00", 0), ("03", 0)])
def test_ledger_empty_is_not_a_failed_lookup(monkeypatch, code, total):
    monkeypatch.setattr(requests, "request", lambda *a, **k: Reply(
        {"response": {"header": {"resultCode": code}, "body": {"totalCount": total, "items": ""}}}))
    assert lookups.lookup_ledger("unit-test", *QUERY) == ([], 0)


def test_auth_and_network_errors_are_safe(monkeypatch):
    for response in [Reply({}, 403), Reply({"response": {"header": {"resultCode": "30"}}})]:
        monkeypatch.setattr(requests, "request", lambda *a, **k: response)
        with pytest.raises(lookups.LookupError, match="인증키|이용 권한") as err:
            lookups.lookup_ledger("do-not-print", *QUERY)
        assert "do-not-print" not in str(err.value)

    def timeout(*args, **kwargs):
        raise requests.Timeout("URL contains do-not-print")

    monkeypatch.setattr(requests, "request", timeout)
    with pytest.raises(lookups.LookupError, match="연결") as err:
        lookups.lookup_ledger("do-not-print", *QUERY)
    assert "do-not-print" not in str(err.value)


def test_rejects_invalid_parcel_before_network(monkeypatch):
    monkeypatch.setattr(requests, "request", lambda *a, **k: pytest.fail("invalid query sent"))
    with pytest.raises(lookups.LookupError):
        lookups.lookup_ledger("unit-test", "41135", "", "0", "", "0")


def test_address_search_uses_parcel_fields_to_query_ledger(monkeypatch):
    def request(method, url, **options):
        if url == lookups.ADDRESS_URL:
            assert method == "POST" and "params" not in options
            assert options["data"]["keyword"] == "성남시청" and options["data"]["currentPage"] == 1
            return Reply({"results": {"common": {"errorCode": "0", "totalCount": "1"}, "juso": [{
                "roadAddr": "경기도 성남시 중원구 성남대로 997", "jibunAddr": "여수동 200",
                "admCd": "4113310600", "lnbrMnnm": "200", "lnbrSlno": "0", "mtYn": "0",
                "buldMnnm": "997", "bdMgtSn": "4113310600101510000000001"}]}})
        assert url == lookups.LEDGER_URL and method == "GET"
        p = options["params"]
        assert [p[k] for k in ("sigunguCd", "bjdongCd", "platGbCd", "bun", "ji")] == [
            "41133", "10600", "0", "0200", "0000"]
        return Reply({"response": {"header": {"resultCode": "00"}, "body": {"totalCount": 0}}})
    monkeypatch.setattr(requests, "request", request)
    matches, total = lookups.search_addresses("address-unit", "성남시청")
    assert total == 1 and lookups.lookup_ledger("ledger-unit", *matches[0].ledger_args()) == ([], 0)


def test_address_service_separates_no_matches_and_key_error(monkeypatch):
    for code in ("0", "E0001"):
        monkeypatch.setattr(requests, "request", lambda *a, **kw: Reply(
            {"results": {"common": {"errorCode": code, "totalCount": "0"}, "juso": None}}))
        if code == "0":
            assert lookups.search_addresses("unit", "가상주소") == ([], 0)
        else:
            with pytest.raises(lookups.LookupError, match="E0001"):
                lookups.search_addresses("unit", "주소")


def test_address_connection_timeout_uses_official_parcel_and_live_ledger(monkeypatch):
    def request(method, url, **options):
        if url == lookups.ADDRESS_URL:
            raise requests.ConnectTimeout("private-request")
        assert url == lookups.LEDGER_URL
        p = options["params"]
        assert (p["sigunguCd"], p["bjdongCd"], p["platGbCd"], p["bun"], p["ji"]) == (
            "41135", "10800", "0", "0585", "0000")
        return Reply({"response": {"header": {"resultCode": "00"}, "body": {"totalCount": 1,
                     "items": {"item": {"dongNm": "918", "bldNm": "판교원마을", "mainPurpsCdNm": "공동주택"}}}}})
    monkeypatch.setattr(requests, "request", request)
    matches, total = lookups.search_addresses("unit", "서판교로 29")
    assert total == 1 and "TCP 연결 시간 초과 (business.juso.go.kr:443, 5초)" in matches[0].fallback_reason
    rows, _ = lookups.lookup_ledger("unit", *matches[0].ledger_args())
    row, = lookups.matching_buildings(rows, "918")
    assert (row["건물명"], row["주용도"]) == ("판교원마을", "공동주택")
    with pytest.raises(lookups.LookupError, match="연결 시간 초과") as err:
        lookups.search_addresses("unit", "서울특별시 서판교로 29")
    assert "private-request" not in str(err.value)


def test_snapshot_does_not_override_live_address_answer_or_rejected_key(monkeypatch):
    monkeypatch.setattr(requests, "request", lambda *a, **kw: Reply(
        {"results": {"common": {"errorCode": "0", "totalCount": "0"}}}))
    assert lookups.search_addresses("unit", "서판교로 29") == ([], 0)
    monkeypatch.setattr(requests, "request", lambda *a, **kw: Reply({}, 403))
    with pytest.raises(lookups.LookupError, match="403"):
        lookups.search_addresses("unit", "서판교로 29")


def test_address_incomplete_parcel_is_not_sent_as_a_land_lot():
    match = lookups.AddressMatch("도로", "지번", "", "4113310600", "", "200", "0")
    with pytest.raises(lookups.LookupError, match="필지"):
        match.ledger_args()
    mountain = lookups.AddressMatch("도로", "산 2-3", "", "4113310600", "1", "2", "3")
    assert mountain.ledger_args() == ("41133", "10600", "1", "2", "3")


def test_document_address_stops_before_unit_and_keeps_distinct_candidates():
    lines = [(1, "소재지: 경기도 성남시 분당구 서판교로 29, 918동 101호"),
             (1, "연락처 010-0000-0000"), (2, "경기도 성남시 분당구 서판교로 29"),
             (2, "소재지 경기도 성남시 분당구 판교동 585 (판교원마을)")]
    assert lookups.document_addresses(lines) == [
        (1, "경기도 성남시 분당구 서판교로 29"), (2, "경기도 성남시 분당구 판교동 585")]


def test_document_address_uses_ocr_geometry_and_never_joins_pages():
    def word(page, text, left, top):
        return {"쪽": page, "텍스트": text, "왼쪽": left, "위": top, "아래": top + 10}
    tokens = [word(1, "29", 65, 11), word(2, "보증금", 5, 10), word(1, "서판교로", 36, 10),
              word(1, "분당구", 15, 12), word(1, "918동", 15, 40)]
    assert lookups.document_addresses(lookups.ocr_address_lines(tokens)) == [(1, "분당구 서판교로 29")]


def test_image_only_pdf_has_no_guessed_address():
    doc = PdfWriter()
    doc.add_blank_page(width=100, height=100)
    data = io.BytesIO()
    doc.write(data)
    assert lookups.document_addresses(lookups.pdf_address_lines(data.getvalue())) == []


def test_document_buildings_are_page_scoped_and_match_only_the_whole_designation():
    lines = [(1, "소재지 판교동 585"), (1, "조회할 동 918동"), (1, "제918동 101호"),
             (2, "919 동"), (3, "판교1동 행정복지센터")]
    assert lookups.document_buildings(lines) == [(1, "918"), (2, "919")]
    rows = [{"동": value} for value in ("제918동", "918", "1918", "경비실918", "918동 상가")]
    assert lookups.matching_buildings(rows, "918") == rows[:2]
