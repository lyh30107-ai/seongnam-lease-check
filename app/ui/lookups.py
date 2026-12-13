"""세션 안에서만 문서를 열고 표제부를 조회하는 운영자 화면."""
import hashlib
import os

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError
from app.core.agent.attachments import attachment_from_lines, attachment_from_rows
from app.core.postcode import selected_address
from app.ui.address_picker_component import pick_address
from app.ui.registry import registry_upload, sample_registry

from app.core.lookups import (ADDRESS_PAGE_SIZE, MAX_OCR_BYTES, PAGE_SIZE, LookupError,
                              document_addresses, document_buildings, lookup_ledger, matching_buildings, ocr_address_lines,
                              pdf_address_lines, read_saved_tokens, recognize, search_addresses)

PREPARED_DOCUMENT = "서류 조회에서 선택한 파일"


def prepare_inquiry(attachment):
    st.session_state.prepared_document = attachment
    st.session_state.attach = PREPARED_DOCUMENT
    st.session_state.workspace_view = "문의 검토"
    st.session_state.pop("selected", None)
    st.session_state.open_intake = True
    st.session_state.clear_submitted_attachment = False
    if not st.session_state.get("text", "").strip():
        st.session_state.text = (f"{attachment['unit']} 등기부에 적혀 있는 말소 대상과 남은 권리를 확인해 주세요." if attachment.get("kind") == "registry"
                                 else "첨부한 서류로 임대차계약을 점검해 주세요.")


def attachment_button(attachment):
    st.button("이 서류로 문의 작성", icon=":material/attach_file:",
              on_click=prepare_inquiry, args=(attachment,),
              help="이 파일의 판독값과 원문 근거를 문의에 첨부합니다.")


def setting(name):
    if os.getenv("LEASE_OFFLINE") == "1":
        return ""
    value = os.environ.get(name)
    if not value:
        try:
            value = st.secrets.get(name, "")
        except StreamlitSecretNotFoundError:
            value = ""
    return value.strip()


def ocr_panel():
    source, result = st.columns([2, 3], gap="medium")
    with source.container(border=True, key="document_source"):
        st.markdown("#### 원본 서류")
        mode = st.radio("파일 종류", ["텍스트 PDF", "등기부 PDF", "가상 등기부", "스캔·사진", "저장된 판독 결과"], horizontal=True)
        local_pdf = mode == "텍스트 PDF"
        saved = mode == "저장된 판독 결과"
        if mode == "가상 등기부":
            st.write("CASE-03 · 근저당권 말소와 남은 채권최고액")
            upload = None
        elif mode == "등기부 PDF":
            upload = st.file_uploader("등기사항증명서 PDF", type=["pdf"], key="registry_pdf")
        elif local_pdf:
            upload = st.file_uploader("글자를 선택할 수 있는 PDF", type=["pdf"], key="text_document")
        elif saved:
            upload = st.file_uploader("저장된 OCR 파일 (tokens.json)", type=["json"], key="saved_tokens")
        else:
            upload = st.file_uploader("개인정보를 가린 스캔·사진", type=["png", "jpg", "jpeg", "pdf"],
                                      key="masked_document")
            if upload and upload.size <= MAX_OCR_BYTES and upload.type in ("image/png", "image/jpeg"):
                from PIL import Image, UnidentifiedImageError
                try:
                    with Image.open(upload) as preview:
                        preview.thumbnail((650, 700))
                        st.image(preview.copy(), caption=upload.name, width="stretch")
                except (OSError, ValueError, Image.DecompressionBombError, UnidentifiedImageError):
                    st.caption("미리보기를 표시할 수 없습니다.")
    with result.container(border=True, key="document_result"):
        if mode == "가상 등기부":
            doc = sample_registry("lookup")
            attachment_button(doc)
            return
        st.markdown("#### 등기부 판독" if mode == "등기부 PDF" else "#### 문서 판독")
        read_document(mode, upload, local_pdf, saved)


def read_document(mode, upload, local_pdf, saved):
    previous = st.session_state.get("ocr_result")
    oversized = upload is not None and upload.size > MAX_OCR_BYTES
    data = upload.getvalue() if upload and not oversized else b""
    identity = (mode, hashlib.sha256(data).hexdigest(), upload.name if upload else "")
    if st.session_state.get("document_identity") != identity:
        st.session_state.document_identity = identity
        st.session_state.pop("document_candidates", None)
        st.session_state.pop("document_address", None)
        st.session_state.pop("document_buildings", None)
        st.session_state.pop("lookup_attachment", None)
        new_keyword("doc_")
    if previous and previous[0] != identity:
        st.session_state.pop("ocr_result", None)
        previous = None
    if oversized:
        st.warning("50 MB 이하의 파일을 선택해 주세요.")
        return
    if not upload:
        st.html('<div class="work-empty"><span class="paper-icon" aria-hidden="true"></span>'
                '<strong>원본 서류를 올려 주세요</strong>'
                '<p>문서에서 읽은 주소를 확인한 뒤 해당 필지의 표제부를 조회할 수 있습니다.</p></div>')
        return
    if mode == "등기부 PDF" or (local_pdf and st.session_state.get("lookup_attachment", {}).get("kind") == "registry"):
        registry_upload(data, upload.name, attachment_button)
        return
    if local_pdf:
        try:
            if "lookup_attachment" not in st.session_state:
                lines = list(pdf_address_lines(data))
                if not any(line.strip() for _, line in lines):
                    st.info("텍스트가 없는 스캔 PDF입니다. 등기사항증명서는 아래에서 로컬로 판독하세요.")
                    registry_upload(data, upload.name, attachment_button)
                    return
                if any("등기사항전부증명서" in line.replace(" ", "") for _, line in lines):
                    registry_upload(data, upload.name, attachment_button)
                    return
                remember_document_fields(lines)
                st.session_state.lookup_attachment = attachment_from_lines(data, upload.name, lines)
        except LookupError as error:
            st.error(str(error))
            return
        attachment_button(st.session_state.lookup_attachment)
        document_ledger_panel()
        return
    if saved:
        try:
            rows = read_saved_tokens(data)
        except LookupError as error:
            st.error(str(error))
            return
    elif previous:
        rows = previous[1]
    else:
        if data.startswith(b"%PDF-"):
            st.caption("스캔 등기사항증명서는 ‘등기부 PDF’에서 외부 전송 없이 판독할 수 있습니다.")
        url, secret = setting("CLOVA_OCR_INVOKE_URL"), setting("CLOVA_OCR_SECRET")
        if not (url and secret):
            st.info("스캔 판독은 아직 연결되지 않았습니다. 주소를 알고 있다면 ‘주소로 조회’를 이용하세요.")
            return
        confirmed = st.checkbox("개인정보를 가렸으며 NAVER Cloud로 이 파일을 보내는 데 동의합니다.", disabled=not upload,
                                key=f"ocr_consent_{identity[1]}")
        if st.button("스캔에서 글자 읽기", type="primary", disabled=not (data and confirmed and url and secret)):
            try:
                with st.spinner("CLOVA에서 문자를 판독하는 중…"):
                    rows = recognize(data, url, secret)
            except LookupError as error:
                st.error(str(error))
                return
            st.session_state.ocr_result = (identity, rows)
            st.rerun()
        return
    st.caption(f"{'저장된 판독' if saved else 'CLOVA 응답'} · 인식 단어 {len(rows)}개")
    if rows:
        if "lookup_attachment" not in st.session_state:
            remember_document_fields(ocr_address_lines(rows))
            try:
                st.session_state.lookup_attachment = attachment_from_rows(
                    data, upload.name, rows, source="저장된 OCR (tokens.json)" if saved else "CLOVA OCR 응답")
            except LookupError as error:
                st.error(str(error))
                return
        if st.session_state.lookup_attachment.get("kind") == "registry":
            registry_upload(data, upload.name, attachment_button)
        else:
            attachment_button(st.session_state.lookup_attachment)
            document_ledger_panel()
        with st.expander("판독한 원문과 좌표 보기"):
            needle = st.text_input("인식 단어 찾기", key="ocr_search", placeholder="예: 보증금 또는 150,000,000")
            matched = [row for row in rows if needle.strip() in row["텍스트"]]
            if matched:
                st.dataframe(matched, hide_index=True, width="stretch")
            else:
                st.info("일치하는 단어가 없습니다.")
    else:
        st.info("문서에서 인식한 단어가 없습니다.")


def remember_document_fields(lines):
    lines = list(lines)
    st.session_state.document_candidates = document_addresses(lines)
    st.session_state.document_buildings = document_buildings(lines)


def reset_ledger(prefix=""):
    st.session_state.pop(prefix + "ledger_result", None)
    st.session_state[prefix + "ledger_page"] = 1
    st.session_state.pop(prefix + "ledger_pages", None)


def reset_address_search(prefix=""):
    st.session_state.pop(prefix + "address_result", None)
    st.session_state.pop(prefix + "address_choice", None)
    reset_ledger(prefix)


def new_keyword(prefix=""):
    reset_address_search(prefix)
    st.session_state.pop(prefix + "picker_query", None)
    st.session_state[prefix + "address_page"] = 1
    st.session_state.pop(prefix + "address_pages", None)


def find_parcel(key, keyword, prefix=""):
    if os.getenv("LEASE_OFFLINE") == "1":
        st.caption("오프라인 모드 · 저장된 판독 결과와 표제부를 이용할 수 있습니다.")
        return None
    providers = ["카카오 우편번호", "행안부 주소정보 API"] if key else ["카카오 우편번호"]
    provider = st.radio("주소 검색 서비스", providers, horizontal=True, key=prefix + "provider",
                        on_change=new_keyword, args=(prefix,))
    if provider == "카카오 우편번호":
        if st.button("카카오에서 실시간 주소 찾기", key=prefix + "open_picker", type="primary",
                     disabled=not keyword, help="현재 검색어를 카카오 우편번호 서비스에 보냅니다."):
            reset_ledger(prefix)
            st.session_state[prefix + "picker_query"] = keyword
            st.session_state[prefix + "picker_version"] = st.session_state.get(prefix + "picker_version", 0) + 1
        if not keyword or st.session_state.get(prefix + "picker_query") != keyword:
            return None
        selection = pick_address(keyword, key=f"{prefix}live_postcode_{st.session_state[prefix + 'picker_version']}")
        if not selection:
            return None
        try:
            address = selected_address(selection, keyword)
        except LookupError as error:
            st.warning(str(error))
            return None
        st.caption("카카오 우편번호 · 실시간 선택")
        st.text(address.road)
        return selected_parcel(address)

    pages = st.session_state.get(prefix + "address_pages", 1)
    page = 1
    if pages > 1:
        page = st.number_input("주소 검색 페이지", min_value=1, max_value=pages, step=1,
                               key=prefix + "address_page", on_change=reset_address_search, args=(prefix,))
    result = st.session_state.get(prefix + "address_result")
    if st.button("문서 주소 검색" if prefix else "주소 검색", type="primary" if result is None else "secondary",
                 disabled=not (key and keyword), help="선택한 주소만 주소정보 서비스에 보냅니다."):
        reset_address_search(prefix)
        try:
            with st.spinner("도로명주소를 검색하는 중…"):
                result = search_addresses(key, keyword, page)
            st.session_state[prefix + "address_result"] = result
            st.session_state[prefix + "address_pages"] = max(1, (result[1] + ADDRESS_PAGE_SIZE - 1) // ADDRESS_PAGE_SIZE)
            if pages != st.session_state[prefix + "address_pages"]:
                st.rerun()
        except LookupError as error:
            st.error(str(error))
            return None
    if result is None:
        return None
    matches, total = result
    if not matches:
        st.info("주소 검색 결과가 0건입니다." if total == 0 else f"전체 {total}건입니다. 이전 검색 페이지를 선택해 주세요.")
        return None
    if matches[0].fallback_reason:
        st.caption(f"{matches[0].fallback_reason}. 한국부동산원 성남시 공동주택 주소 자료"
                   " (2026-08-31 기준)에서 도로명과 건물번호를 대조했습니다.")
    pages = (total + ADDRESS_PAGE_SIZE - 1) // ADDRESS_PAGE_SIZE
    st.caption(f"주소 검색 결과 {total}건" + (f" · {page}/{pages}쪽" if pages > 1 else ""))
    labels = [f"{match.road} · {match.lot}" for match in matches]
    choice = st.selectbox("건축물대장을 조회할 주소", labels, index=0 if len(matches) == 1 else None,
                          key=prefix + "address_choice", on_change=reset_ledger, args=(prefix,),
                          placeholder="주소를 선택하세요")
    if choice not in labels:
        return None
    return selected_parcel(matches[labels.index(choice)])


def selected_parcel(address):
    try:
        parcel = address.ledger_args()
    except LookupError as error:
        st.warning(str(error))
        return None
    land = "산" if address.lot_type == "1" else "대지"
    with st.expander("조회에 사용한 필지"):
        st.text(address.lot)
        st.caption(f"법정동코드 {address.code} · {land} · 본번 {address.main_no} · 부번 {address.sub_no}")
    return parcel


def manual_parcel():
    code = st.text_input("법정동코드 10자리", max_chars=10, placeholder="시군구 5자리 + 법정동 5자리")
    left, middle, right = st.columns(3)
    kind = left.selectbox("대지구분", ["0", "1", "2"], format_func={"0": "대지", "1": "산", "2": "블록"}.get)
    main_no = middle.text_input("지번 본번", max_chars=4)
    sub_no = right.text_input("지번 부번", "0", max_chars=4)
    return code[:5], code[5:], kind, main_no.strip(), sub_no.strip() or "0"


def ledger_panel():
    st.subheader("건축물대장 표제부")
    key = setting("DATA_GO_KR_SERVICE_KEY")
    address_key = setting("JUSO_API_KEY")
    if not key:
        st.info("실시간 조회를 사용하려면 건축HUB 건축물대장정보 서비스 활용을 신청하고 DATA_GO_KR_SERVICE_KEY를 설정하세요.")
    mode = st.radio("필지 선택 방법", ["주소 검색", "지번 직접 입력"],
                    horizontal=True, on_change=reset_ledger)
    if mode == "주소 검색":
        keyword = st.text_input("도로명주소 또는 건물명", placeholder="예: 성남시 중원구 성남대로 997",
                                key="address_keyword", on_change=new_keyword).strip()
        parcel = find_parcel(address_key, keyword)
        if parcel is None:
            return
    else:
        parcel = manual_parcel()
    show_ledger_result(key, parcel)


def document_ledger_panel():
    candidates = st.session_state.document_candidates
    if not candidates:
        st.info("문서에서 주소 후보를 찾지 못했습니다. 스캔본은 OCR로 판독하거나 ‘주소로 조회’에서 직접 검색해 주세요.")
        return
    result_area = st.container()
    if len(candidates) == 1:
        selected = candidates[0]
        st.caption(f"문서 {selected[0]}쪽에서 읽은 주소")
        st.text(selected[1])
    else:
        selected = st.selectbox("어느 소재지를 조회할까요?", candidates, index=None,
                                format_func=lambda item: f"{item[0]}쪽 · {item[1]}", key="document_address",
                                on_change=new_keyword, args=("doc_",), placeholder="문서의 소재지를 선택하세요")
    if selected is None:
        return
    numbers = [number for page, number in st.session_state.document_buildings if page == selected[0]]
    target = None
    if len(numbers) == 1 and len(candidates) == 1:
        target = numbers[0]
        st.caption(f"문서에서 읽은 동 · {target}동")
    elif numbers:
        target = st.selectbox("대조할 동", numbers, index=None, format_func=lambda n: f"{n}동",
                              placeholder="문서에서 해당 동을 확인해 주세요",
                              key=f"doc_target_{st.session_state.document_identity[1]}_{selected}")
    address_key, ledger_key = setting("JUSO_API_KEY"), setting("DATA_GO_KR_SERVICE_KEY")
    if not ledger_key:
        st.info("건축물대장 표제부를 조회하려면 DATA_GO_KR_SERVICE_KEY가 필요합니다.")
    parcel = find_parcel(address_key, selected[1], "doc_")
    if parcel:
        show_ledger_result(ledger_key, parcel, "doc_", target, result_area)


def show_ledger_result(key, parcel, prefix="", target=None, result_area=None):
    if st.session_state.get(prefix + "ledger_parcel") != parcel:
        reset_ledger(prefix)
        st.session_state[prefix + "ledger_parcel"] = parcel
    pages = st.session_state.get(prefix + "ledger_pages", 1)
    page = 1
    if pages > 1:
        page = st.number_input("표제부 페이지", min_value=1, max_value=pages, step=1,
                               key=prefix + "ledger_page")
    query = (*parcel, page)
    previous = st.session_state.get(prefix + "ledger_result")
    if previous and previous[0] != query:
        st.session_state.pop(prefix + "ledger_result", None)
        previous = None
    if st.button("건축물대장 확인" if prefix else "표제부 조회",
                 type="secondary" if previous else "primary", disabled=not key):
        st.session_state.pop(prefix + "ledger_result", None)
        try:
            with st.spinner("국토교통부 표제부를 조회하는 중…"):
                rows, total = lookup_ledger(key, *query)
        except LookupError as error:
            st.error(str(error))
            return
        previous = (query, rows, total)
        st.session_state[prefix + "ledger_result"] = previous
        st.session_state[prefix + "ledger_pages"] = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        if pages != st.session_state[prefix + "ledger_pages"]:
            st.rerun()
    if previous:
        _, rows, total = previous
        if result_area is None:
            result_area = st.container()
        with result_area:
            display_ledger(rows, total, page, pages, prefix, target)


def display_ledger(rows, total, page, pages, prefix, target):
    if total == 0:
        st.info("해당 필지의 표제부 조회 결과가 0건입니다.")
    else:
        st.caption(f"국토교통부 건축HUB · 표제부 {total}건" + (f" · {page}/{pages}쪽" if pages > 1 else ""))
        if rows:
            if target:
                matches = matching_buildings(rows, target)
                if len(matches) == 1:
                    row = matches[0]
                    with st.container(border=True):
                        st.markdown(f"#### {target}동 표제부")
                        cols = st.columns(2)
                        for col, field in zip(cols, ("건물명", "주용도")):
                            col.metric(field, row[field] or "기재 없음")
                        if row["기타용도"]:
                            st.text("기타용도 · " + row["기타용도"])
                        attachment = st.session_state.get("lookup_attachment")
                        if prefix == "doc_" and attachment:
                            from app.core.agent.property_sources import ledger_result_document, with_supplement
                            ledger = ledger_result_document(rows, page, rows.index(row))
                            try:
                                bundle = with_supplement(attachment, ledger)
                            except ValueError as error:
                                st.warning(str(error))
                            else:
                                st.button("계약서와 이 표제부로 문의 작성", key="lookup_bundle_to_inquiry",
                                          on_click=prepare_inquiry, args=(bundle,))
                elif matches:
                    st.info(f"이 페이지에서 {target}동 표제부를 {len(matches)}건 찾았습니다.")
                    st.dataframe(matches, hide_index=True, width="stretch")
                else:
                    st.info(f"이 페이지에서 {target}동에 해당하는 표제부를 찾지 못했습니다.")
                with st.expander(f"이번 페이지의 표제부 {len(rows)}건 보기"):
                    st.dataframe(rows, hide_index=True, width="stretch", key=prefix + "ledger_table")
            else:
                st.dataframe(rows, hide_index=True, width="stretch", key=prefix + "ledger_table")
        else:
            st.info("이 페이지에 표제부가 없습니다.")


def show_lookups():
    from app.ui.property_review import show_property_review
    ocr_tab, ledger_tab, compare_tab = st.tabs(["문서로 조회", "주소로 조회", "저장 서류 대조"])
    with compare_tab:
        show_property_review()
    with ocr_tab:
        ocr_panel()
    with ledger_tab:
        with st.container(border=True, key="direct_ledger"):
            ledger_panel()
