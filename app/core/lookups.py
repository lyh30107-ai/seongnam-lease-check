"""CLOVA General OCR 및 건축HUB 표제부 조회. 응답 본문과 인증 정보는 로깅하지 않는다."""
import io
import http.client
import json
import math
import re
import socket
import ssl
import time
import uuid
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

import requests
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.core.address_index import find_addresses


ADDRESS_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
ADDRESS_PAGE_SIZE = 10
LEDGER_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
PAGE_SIZE = 50
MAX_OCR_BYTES = 50_000_000


class LookupError(ValueError):
    pass


class AddressUnavailable(LookupError):
    """The address provider did not deliver a usable HTTP response."""


def _transport_reason(error):
    # Classify the exception chain without exposing request bodies, keys or URLs.
    current = error
    seen = set()
    reasons = []
    while isinstance(current, BaseException) and id(current) not in seen:
        seen.add(id(current))
        reasons.append(current)
        current = (getattr(current, "reason", None) or current.__cause__ or current.__context__
                   or (current.args[0] if current.args else None))
    categories = (
        (ssl.SSLCertVerificationError, "TLS 인증서 검증 실패"),
        (socket.gaierror, "DNS 이름 조회 실패"),
        (http.client.RemoteDisconnected, "응답 전 원격 연결 종료"),
        (ConnectionResetError, "연결 재설정"),
        (ConnectionRefusedError, "서버 연결 거부"),
        (requests.exceptions.ConnectTimeout, "TCP 연결 시간 초과 (business.juso.go.kr:443, 5초)"),
        (requests.exceptions.ReadTimeout, "응답 대기 시간 초과"),
        ((TimeoutError, requests.Timeout), "시간 초과"),
        ((ssl.SSLError, requests.exceptions.SSLError), "TLS 연결 실패"),
        (requests.exceptions.ProxyError, "프록시 연결 실패"),
    )
    return next((label for kind, label in categories if any(isinstance(e, kind) for e in reasons)),
                "네트워크 전송 실패")


def _call(method, url, **options):
    try:
        timeout = (5, 12) if url == ADDRESS_URL else (5, 60)
        response = requests.request(method, url, timeout=timeout, allow_redirects=False, **options)
    except requests.RequestException as error:
        if url == ADDRESS_URL:
            raise AddressUnavailable(f"주소정보 API · {_transport_reason(error)}") from None
        raise LookupError("기관 서버에 연결하지 못했습니다. 연결 상태를 확인해 주세요.") from None
    if url == ADDRESS_URL and response.status_code in (502, 503, 504):
        raise AddressUnavailable(f"주소정보 API · HTTP {response.status_code}")
    if response.status_code != 200:
        help_text = {401: "인증 설정을 확인해 주세요.", 403: "키와 서비스 이용 권한을 확인해 주세요.",
                     429: "호출 한도를 확인해 주세요."}.get(response.status_code, "기관의 응답 상태를 확인해 주세요.")
        raise LookupError(f"기관 응답 HTTP {response.status_code}. {help_text}")
    try:
        payload = response.json()
    except ValueError:
        raise LookupError("기관에서 JSON 대신 다른 형식을 반환했습니다. 인증키와 활용 승인을 확인해 주세요.") from None
    if not isinstance(payload, dict):
        raise LookupError("기관 응답 구조를 확인할 수 없습니다.")
    return payload


def _token(page, text, score, bbox, unit):
    if not isinstance(text, str) or not text.strip():
        raise LookupError("인식 단어가 비어 있습니다.")
    if type(score) not in (float, int) or not 0 <= score <= 1:
        raise LookupError("OCR 신뢰도가 올바르지 않습니다.")
    if (not isinstance(bbox, list) or len(bbox) != 4
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in bbox)
            or bbox[0] > bbox[2] or bbox[1] > bbox[3]):
        raise LookupError("OCR 좌표가 올바르지 않습니다.")
    if unit == "정규화" and any(not 0 <= v <= 1 for v in bbox):
        raise LookupError("저장된 OCR 위치가 0~1 정규화 좌표 범위를 벗어났습니다.")
    return {"쪽": page, "텍스트": text, "신뢰도": score, "좌표 단위": unit,
            "왼쪽": bbox[0], "위": bbox[1], "오른쪽": bbox[2], "아래": bbox[3]}


def read_saved_tokens(data):
    try:
        doc = json.loads(data)
        pages = doc["pages"]
        if not isinstance(pages, list) or not pages:
            raise LookupError("저장된 쪽이 없습니다.")
        rows = []
        seen = set()
        for page in pages:
            number = page["page"]
            if type(number) is not int or number < 1 or number in seen or not isinstance(page["tokens"], list):
                raise LookupError("저장된 쪽 번호 또는 단어 목록이 올바르지 않습니다.")
            seen.add(number)
            for token in page["tokens"]:
                rows.append(_token(number, token["text"], token["confidence"], token["bbox_norm"], "정규화"))
        return rows
    except (KeyError, TypeError, UnicodeError, json.JSONDecodeError, RecursionError):
        raise LookupError("쪽별 tokens와 bbox_norm이 포함된 tokens.json을 선택해 주세요.") from None


def pdf_address_lines(data):
    """로컬 PDF의 텍스트 레이어에서 쪽 번호와 줄을 읽는다."""
    if not data.startswith(b"%PDF-") or len(data) > MAX_OCR_BYTES:
        raise LookupError("50 MB 이하의 PDF를 선택해 주세요.")
    try:
        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted:
            raise LookupError("암호를 해제한 PDF를 선택해 주세요.")
        if not 1 <= len(pdf.pages) <= 10:
            raise LookupError("1~10쪽으로 나눈 PDF를 선택해 주세요.")
        for page_no, page in enumerate(pdf.pages, 1):
            for line in page.extract_text(extraction_mode="layout").splitlines():
                yield page_no, line
    except (PyPdfError, OSError, IndexError, KeyError, TypeError, RecursionError):
        raise LookupError("PDF의 텍스트를 읽지 못했습니다. 파일을 확인해 주세요.") from None


def ocr_word_lines(rows):
    """같은 쪽·줄의 OCR 단어를 왼쪽부터 반환한다. 원래 좌표를 보존한다."""
    words = []
    anchor = None
    for row in sorted(rows, key=lambda r: (r["쪽"], (r["위"] + r["아래"]) / 2, r["왼쪽"])):
        center = (row["위"] + row["아래"]) / 2
        height = row["아래"] - row["위"]
        if anchor and (row["쪽"] != anchor[0] or center - anchor[1] > 0.5 * min(height, anchor[2])):
            yield anchor[0], sorted(words, key=lambda w: w["왼쪽"])
            words = []
        if not words:
            anchor = (row["쪽"], center, height)
        words.append(row)
    if words:
        yield anchor[0], sorted(words, key=lambda w: w["왼쪽"])


def ocr_address_lines(rows):
    """저장된 정규화 좌표와 CLOVA 픽셀 좌표 모두 같은 줄의 왼쪽부터 읽는다."""
    for page, words in ocr_word_lines(rows):
        yield page, " ".join(word["텍스트"] for word in words)


_ADMIN = r"(?:[가-힣]+(?:특별자치도|특별자치시|광역시|특별시|도|시|군|구|읍|면)\s+)"
_ROAD = r"[가-힣A-Za-z0-9·.]+(?:대로|로|길)\s*\d+(?:-\d+)?"
_LOT = r"[가-힣0-9]+(?:동|리|가)\s+(?:산\s*)?\d+(?:-\d+)?"
_ADDRESS = re.compile(rf"(?<![가-힣A-Za-z0-9])(?:{_ADMIN}{{0,4}}{_ROAD}|{_ADMIN}{{1,4}}{_LOT})(?![0-9가-힣-])")


def document_addresses(lines):
    """검색에 필요한 주소까지만 추출해 동·호수와 기명 정보를 제외한다."""
    found = {}
    for page_no, line in lines:
        for match in _ADDRESS.finditer(line):
            address = " ".join(match.group().split())
            found.setdefault(address, page_no)
    return [(page_no, address) for address, page_no in found.items()]


_DONG_NUMBER = re.compile(r"(?<![가-힣A-Za-z0-9])(?:제\s*)?(\d{1,4})\s*동(?=\s|[,.)/]|$|\d{1,4}\s*호)")


def document_buildings(lines):
    found = {}
    for page, line in lines:
        for match in _DONG_NUMBER.finditer(line):
            found[(page, match.group(1))] = None
    return list(found)


def matching_buildings(rows, number):
    """숫자 동 명칭 전체가 맞는 행만 대조한다."""
    return [row for row in rows if
            re.fullmatch(rf"(?:제\s*)?{re.escape(number)}\s*(?:동)?", str(row["동"]).strip())]


def recognize(data, invoke_url, secret):
    if not invoke_url or not secret:
        raise LookupError("CLOVA 호출 주소와 Secret Key를 설정해 주세요.")
    if not 0 < len(data) <= MAX_OCR_BYTES:
        raise LookupError("50 MB 이하의 문서를 선택해 주세요.")
    signatures = {b"%PDF-": "pdf", b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpg"}
    fmt = next((name for signature, name in signatures.items() if data.startswith(signature)), None)
    if fmt is None:
        raise LookupError("PDF, PNG 또는 JPEG 파일을 선택해 주세요.")
    expected_pages = 1
    if fmt == "pdf":
        try:
            doc = PdfReader(io.BytesIO(data))
            if doc.is_encrypted:
                raise LookupError("암호를 해제한 PDF를 선택해 주세요.")
            expected_pages = len(doc.pages)
        except (PyPdfError, OSError, IndexError):
            raise LookupError("PDF를 열 수 없습니다. 파일을 확인해 주세요.") from None
        if not 1 <= expected_pages <= 10:
            raise LookupError("PDF 한 파일에서 1~10쪽을 판독할 수 있습니다.")
    url = invoke_url.strip().rstrip("/")
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or not parts.hostname.endswith(".apigw.ntruss.com")
            or parts.username or parts.password or parts.query or parts.fragment):
        raise LookupError("NAVER Cloud가 발급한 HTTPS APIGW Invoke URL을 입력해 주세요.")
    if not url.endswith("/general"):
        url += "/general"
    request_id = str(uuid.uuid4())
    message = {"version": "V2", "lang": "ko", "requestId": request_id, "timestamp": int(time.time() * 1000),
               "images": [{"name": "masked", "format": fmt}]}
    payload = _call("POST", url, headers={"X-OCR-SECRET": secret}, data={"message": json.dumps(message)},
                    files={"file": (f"masked.{fmt}", data)})
    if payload.get("requestId") != request_id or payload.get("version") != "V2":
        raise LookupError("요청 ID 또는 OCR 응답 버전이 일치하지 않습니다.")
    images = payload.get("images")
    if not isinstance(images, list) or not images:
        raise LookupError("CLOVA에서 판독 결과를 받지 못했습니다.")
    rows = []
    seen = set()
    try:
        for i, image in enumerate(images):
            if image.get("inferResult") != "SUCCESS":
                raise LookupError("일부 페이지의 OCR이 실패했습니다. 문서 형식과 판독 가능 여부를 확인해 주세요.")
            index = (image.get("convertedImageInfo") or {}).get("pageIndex", i)
            if type(index) is not int or index < 0 or index in seen:
                raise LookupError("OCR 쪽 번호가 올바르지 않습니다.")
            seen.add(index)
            for field in image["fields"]:
                points = field["boundingPoly"]["vertices"]
                if not isinstance(points, list) or len(points) < 3:
                    raise LookupError("CLOVA가 인식 위치를 반환하지 않았습니다.")
                xs, ys = zip(*[(p["x"], p["y"]) for p in points])
                rows.append(_token(index + 1, field["inferText"], field["inferConfidence"],
                                   [min(xs), min(ys), max(xs), max(ys)], "픽셀"))
    except (KeyError, TypeError, AttributeError, IndexError):
        raise LookupError("CLOVA 응답에 단어 또는 좌표 정보가 누락됐습니다.") from None
    if seen != set(range(expected_pages)):
        raise LookupError("문서 쪽수와 CLOVA가 반환한 쪽수가 일치하지 않습니다.")
    return rows


@dataclass(frozen=True)
class AddressMatch:
    road: str
    lot: str
    name: str
    code: str
    lot_type: str
    main_no: str
    sub_no: str
    fallback_reason: str = ""

    def ledger_args(self):
        if (not re.fullmatch(r"[0-9]{10}", self.code) or self.lot_type not in {"0", "1"}
                or not re.fullmatch(r"[0-9]{1,4}", self.main_no) or int(self.main_no) == 0
                or not re.fullmatch(r"[0-9]{1,4}", self.sub_no)):
            raise LookupError("이 후보의 필지 정보가 불완전합니다. 지번 직접 입력으로 확인해 주세요.")
        return self.code[:5], self.code[5:], self.lot_type, self.main_no, self.sub_no


def search_addresses(key, keyword, page=1):
    if not key:
        raise LookupError("도로명주소 검색 승인키(JUSO_API_KEY)를 설정해 주세요.")
    if not keyword.strip() or page < 1:
        raise LookupError("검색할 도로명주소나 건물명을 입력해 주세요.")
    try:
        payload = _call("POST", ADDRESS_URL, data={"confmKey": key.strip(), "keyword": keyword.strip(),
                        "currentPage": page, "countPerPage": ADDRESS_PAGE_SIZE, "resultType": "json", "hstryYn": "N"})
    except AddressUnavailable as error:
        indexed = find_addresses(keyword, seongnam_scope=True)
        if not indexed:
            raise LookupError(f"{error}. 성남시 공동주택 주소 자료에서도 일치하는 도로명과 건물번호를 찾지 못했습니다.") from None
        start = (page - 1) * ADDRESS_PAGE_SIZE
        return [AddressMatch(row.road, row.lot, "", row.code, row.lot_type, row.main_no, row.sub_no, str(error))
                for row in indexed[start:start + ADDRESS_PAGE_SIZE]], len(indexed)
    try:
        result = payload["results"]
        common = result["common"]
        code = str(common["errorCode"])
        if code != "0":
            label = code if re.fullmatch(r"[A-Z0-9]{1,10}", code) else "미상"
            raise LookupError(f"주소검색 실패(기관 코드 {label}). 승인키 및 검색어를 확인해 주세요.")
        try:
            total = int(common["totalCount"])
        except (TypeError, ValueError):
            raise LookupError("주소검색 응답의 전체 건수가 올바르지 않습니다.") from None
        if total < 0:
            raise LookupError("주소검색 응답의 전체 건수가 올바르지 않습니다.")
        if (page - 1) * ADDRESS_PAGE_SIZE >= total:
            return [], total
        items = result["juso"]
        if not isinstance(items, list) or not items:
            raise LookupError("주소검색 결과에 주소 목록이 없습니다.")
        fields = ("roadAddr", "jibunAddr", "bdNm", "admCd", "mtYn", "lnbrMnnm", "lnbrSlno")
        rows = []
        for item in items:
            values = ["" if item.get(k) is None else str(item[k]).strip() for k in fields]
            if not values[0] or not values[1]:
                raise LookupError("주소검색 응답에서 도로명·지번 주소를 확인할 수 없습니다.")
            rows.append(AddressMatch(*values))
        return rows, total
    except (KeyError, TypeError, AttributeError):
        raise LookupError("주소검색 기관의 응답 구조를 확인할 수 없습니다.") from None


def lookup_ledger(service_key, district, legal_dong, lot_type, main_no, sub_no, page=1):
    if not service_key:
        raise LookupError("건축HUB 서비스를 신청한 공공데이터포털 인증키를 설정해 주세요.")
    if not re.fullmatch(r"[0-9]{5}", district) or not re.fullmatch(r"[0-9]{5}", legal_dong):
        raise LookupError("시군구와 법정동 코드는 각각 숫자 다섯 자리입니다.")
    if (lot_type not in {"0", "1", "2"} or not re.fullmatch(r"[0-9]{1,4}", main_no)
            or not re.fullmatch(r"[0-9]{1,4}", sub_no) or int(main_no) == 0 or page < 1):
        raise LookupError("대지구분과 지번을 확인해 주세요. 본번은 1~9999, 부번은 0~9999입니다.")
    params = {"serviceKey": unquote(service_key.strip()), "sigunguCd": district, "bjdongCd": legal_dong,
              "platGbCd": lot_type, "bun": main_no.zfill(4), "ji": sub_no.zfill(4), "_type": "json",
              "numOfRows": PAGE_SIZE, "pageNo": page}
    payload = _call("GET", LEDGER_URL, params=params)
    try:
        response = payload["response"]
        code = str(response["header"]["resultCode"])
        if code == "03":  # NODATA_ERROR
            return [], 0
        if code not in {"00", "000", "0"}:
            label = code if re.fullmatch(r"[0-9]{1,3}", code) else "미상"
            raise LookupError(f"건축HUB 조회 실패(기관 코드 {label}). 인증키·활용 승인과 입력값을 확인해 주세요.")
        body = response["body"]
        try:
            total = int(body["totalCount"])
        except (ValueError, TypeError):
            raise LookupError("건축HUB 응답에 올바른 전체 건수가 없습니다.") from None
        if total < 0:
            raise LookupError("건축HUB 응답의 전체 건수가 올바르지 않습니다.")
        if (page - 1) * PAGE_SIZE >= total:
            return [], total
        items = body["items"]["item"]
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list) or not items or not all(isinstance(item, dict) for item in items):
            raise LookupError("건축HUB의 표제부 목록이 올바르지 않습니다.")
        fields = {"건물명": "bldNm", "동": "dongNm", "도로명주소": "newPlatPlc",
                  "지번주소": "platPlc", "주용도": "mainPurpsCdNm", "기타용도": "etcPurps"}
        rows = [{label: item.get(key) or "" for label, key in fields.items()} for item in items]
        return rows, total
    except (KeyError, TypeError, AttributeError):
        raise LookupError("건축HUB 응답에서 표제부를 확인할 수 없습니다.") from None
