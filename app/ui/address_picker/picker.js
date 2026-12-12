"use strict";

const picker = document.getElementById("picker");
const statusLine = document.getElementById("status");
const again = document.getElementById("again");
let parentOrigin = "*";
let keyword = "";
let sdkReady = false;
let sdkFailed = false;

function send(type, data) {
  window.parent.postMessage({isStreamlitMessage: true, type, ...data}, parentOrigin);
}

function resize() {
  send("streamlit:setFrameHeight", {height: Math.ceil(document.body.getBoundingClientRect().height) + 2});
}

function message(text, retry) {
  picker.hidden = true;
  statusLine.textContent = text;
  again.hidden = !retry;
  resize();
}

function postcodeUnavailable() {
  sdkFailed = true;
  message("카카오 주소 검색창에 연결하지 못했습니다. 검색을 닫고 다시 열어 주세요.", false);
}

function search() {
  if (sdkFailed) {
    postcodeUnavailable();
    return;
  }
  if (!sdkReady || !keyword) return;
  const requested = keyword;
  picker.replaceChildren();
  picker.hidden = false;
  statusLine.textContent = "건축물대장을 조회할 주소를 선택하세요.";
  again.hidden = true;
  resize();
  try {
    new kakao.Postcode({
      width: "100%",
      height: "100%",
      autoMapping: false,
      oncomplete(data) {
        if (requested !== keyword) return;
        const {roadAddress, jibunAddress, bcode} = data;
        if (!roadAddress || !jibunAddress || !/^\d{10}$/.test(bcode)) {
          message("도로명과 지번이 함께 표시된 주소를 선택해 주세요.", true);
          return;
        }
        message("선택한 주소 · " + roadAddress, true);
        send("streamlit:setComponentValue", {
          dataType: "json", value: {keyword: requested, roadAddress, jibunAddress, bcode}
        });
      }
    }).embed(picker, {q: requested});
  } catch (_) {
    message("주소 검색창을 열 수 없습니다. 다시 시도해 주세요.", true);
  }
}

function postcodeLoaded() {
  sdkReady = typeof window.kakao?.Postcode === "function";
  if (!sdkReady) return postcodeUnavailable();
  search();
}

window.addEventListener("message", event => {
  if (event.source !== window.parent || event.data?.type !== "streamlit:render") return;
  parentOrigin = event.origin;
  const next = event.data.args?.keyword;
  if (typeof next !== "string" || !next || next === keyword) return;
  keyword = next;
  search();
});

again.addEventListener("click", () => {
  send("streamlit:setComponentValue", {dataType: "json", value: null});
  search();
});
send("streamlit:componentReady", {apiVersion: 1});
resize();
