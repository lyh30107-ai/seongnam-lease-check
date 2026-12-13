// Shared, buildless dashboard. Only escaped text from the inbox enters the DOM.
const paths = {
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 6-2.7 7-2.7 8.5 0 .8.6 1.2 1.5 1.2h14.4c.9 0 1.5-.4 1.5-1.2C20.7 15 18 14 18 8ZM10 21a2.9 2.9 0 0 0 4 0"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18M8 14h.01M12 14h.01M16 14h.01M8 17h.01M12 17h.01"/>',
  inbox: '<path d="M3 14 6 5a2 2 0 0 1 2-1.3h8A2 2 0 0 1 18 5l3 9v4.5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 14h5l1.8 2.5h4.4L16 14h5"/><path d="M9.5 8h5M8.5 11h7"/>',
  mail: '<rect x="2.5" y="4.5" width="19" height="15" rx="3"/><path d="m3 6 8 6.3a1.7 1.7 0 0 0 2 0L21 6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1"/>',
  next: '<path d="m9 6 6 6-6 6"/>',
  back: '<path d="m15 6-6 6 6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  clock: '<circle cx="12" cy="12" r="9.3"/><path d="M12 6.5V12l3.4 2.1"/>',
  alert: '<path d="M10.3 4a2 2 0 0 1 3.4 0l8.1 14a1.9 1.9 0 0 1-1.7 2.8H3.9A1.9 1.9 0 0 1 2.2 18Z"/><path d="M12 9v4.3M12 17h.01" stroke-width="2.3"/>',
  done: '<path d="M21 11.5V12a9 9 0 1 1-5-8M9 11.5l3.1 3.1L21 5.7"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  edit: '<path d="M12 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-7M18 2.8a2.2 2.2 0 0 1 3.2 3.1l-10 10-4 1 1-4Z"/>',
  search: '<circle cx="10.4" cy="10.4" r="7.3"/><path d="m16 16 5 5"/>',
  language: '<path d="M2 5h12M8 2v3M4 8c1 3 3 5 7 7m0-10c-1 5-4 9-9 11M12 21l4.5-11h1L22 21m-8-3h6"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8ZM14 2v6h6M8 12h8M8 16h5"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.1M3 12h.1M3 18h.1"/>',
  close: '<path d="M6 6l12 12M6 18 18 6"/>',
  info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.7h.01"/>',
  chart:'<path d="M4 20V10m8 10V4m8 16v-7" stroke-width="3.5"/>',
  book:'<path d="M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14"/>',
  refresh:'<path d="M3 11a9 9 0 1 1 1.5 6M3 4v7h7"/>',
  clip:'<path d="M20 11 11 20A5.7 5.7 0 0 1 3 12L13 2a4 4 0 0 1 5.7 5.7l-10 10a2.1 2.1 0 0 1-3-3L15 5.5"/>'
};
const icon=(key,size=20)=>`<svg width="${size}" height="${size}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">${paths[key]||''}</svg>`;
const logo=`<svg width="36" height="36" viewBox="0 0 40 40" fill="none" aria-hidden="true"><path d="M3 16Q3 14 5 12.3L17.3 3Q20 1 22.7 3L35 12.3Q37 14 37 16v16a5 5 0 0 1-5 5H8a5 5 0 0 1-5-5Z" fill="#008775"/><path d="M5 12.3 17.3 3Q20 1 22.7 3L35 12.3 20 22Z" fill="#14AD98"/><path d="m11.4 21.2 6.1 6.1 11.6-12" stroke="white" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const routes=['일반 회신 검토','전문 검토','자료 보완'];
const pages=['홈','문의 검토','서류 조회','운영 현황','처리 절차'];
const colors=['#0CA892','#6485EF','#FFB34C'];
const waiting=t=>t.status==='검토 대기';
const filters=[
  ['전체 문의','inbox','blue',()=>true],['검토 대기','clock','amber',waiting],
  ['우선 확인','alert','red',t=>waiting(t)&&t.priority],['담당자 처리','done','teal',t=>!waiting(t)]
];
const handledHint='현재 승인, 모의 발송, 보완 요청 또는 이관 상태인 문의';
function localTime(timestamp, today) {
  const parts=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul',dateStyle:'short',timeStyle:'short'}).format(new Date(timestamp));
  return parts.slice(0,10)===today ? parts.slice(-5) : parts.slice(5,10).replace('-','.');
}
function button(action, label, glyph, cls='secondary', arg='') {
  return `<button class="btn ${cls}" data-go="${action}" data-value="${esc(arg)}">${glyph?icon(glyph,19):''}${esc(label)}</button>`;
}
function header(d) {
  const count=d.rows.filter(filters[2][3]).length;
  return `<header class="mast"><div class="bar wrap">
    <button class="brand" data-go="nav" data-value="홈">${logo}성남 임대차</button>
    <nav aria-label="주 메뉴">${pages.map(p=>`<button data-go="nav" data-value="${p}" ${d.page===p?'aria-current="page"':''}>${p}</button>`).join('')}</nav>
    <div class="tools"><button class="bell" data-go="attention" aria-label="우선 확인 알림 ${count}건">${icon('bell',23)}${count?'<i></i>':''}</button>
    <button class="profile" data-go="settings" aria-label="담당자 설정"><span class="avatar">${icon('user',20)}</span><span>${esc(d.name||'담당자')}</span>${icon('down',16)}</button></div>
  </div></header>`;
}
function hero(d) {
  return `<section class="hero">
    <div class="date">${icon('calendar',17)}${esc(d.date)}</div>
    <h1>임대차 문의 검토함</h1>
    <p>AI가 분류한 문의와 회신 초안을 원문 근거와 함께 검토하세요.</p>
    <div class="actions">${button('new','새 문의 접수','plus','primary') + button('list','문의 검토하기','inbox','secondary','1')}</div>
  </section>`;
}
function stats(rows) {
  return `<section class="stats" aria-label="처리 상태별 문의 수">${filters.map(([label,glyph,tone,test],i)=>`
    <button class="sheet stat" data-go="list" data-value="${i}" ${i===3?`title="${handledHint}"`:''}>
    <span class="glyph ${tone}">${icon(glyph,26)}</span>
    <span class="stat-copy"><span>${label}</span><strong>${rows.filter(test).length.toLocaleString('ko-KR')}<small>건</small></strong></span>
    ${icon('next',18)}</button>`).join('')}</section>`;
}
function donut(rows) {
  let offset=0;
  const rings=routes.map((r,i)=>{
    const n=rows.filter(t=>t.route===r).length;
    const amount=rows.length?n/rows.length*100:0;
    const gap=amount===100?0:Math.min(.7,amount/3);
    const slice=amount?`<circle cx="90" cy="90" r="76" fill="none" stroke="${colors[i]}" stroke-width="22" pathLength="100" stroke-dasharray="${amount-gap} ${100-amount+gap}" stroke-dashoffset="${-offset}" transform="rotate(-90 90 90)"/>`:'';
    offset+=amount;
    return {slice,n,amount};
  });
  return `<section class="sheet chart">
    <div class="sheet-top"><h2>문의 배정 현황</h2><button class="quiet" data-go="nav" data-value="운영 현황" aria-label="운영 현황 보기">${icon('chart',19)}</button></div>
    <div class="chart-body">
    <div class="ring"><svg viewBox="0 0 180 180" aria-hidden="true">${rows.length?rings.map(x=>x.slice).join(''):'<circle cx="90" cy="90" r="76" stroke="#EAF0F4" fill="none" stroke-width="22"/>'}</svg>
    <div><span>전체 문의</span><strong>${rows.length}<small>건</small></strong></div></div>
    <div class="legend">${routes.map((r,i)=>`<button data-go="route" data-value="${r}"><i style="background:${colors[i]}"></i>${r}<b>${rings[i].n}건</b><span>${Math.round(rings[i].amount)}%</span></button>`).join('')}</div>
    </div></section>`;
}
function rowHtml(t,d,full=false) {
  const type=({'피해·긴급':'red','서류 내용 확인':'blue','계약 점검 요청':'purple','제도 질문':'teal'})[t.category]||'gray';
  const routeIdx=routes.indexOf(t.route);
  const title=esc(t.text);
  return `<button class="entry" data-go="open" data-value="${esc(t.id)}" title="${title}">
    <span class="tag ${type}">${esc(t.category)}</span>
    <span class="subject">${t.priority&&waiting(t)?`<span class="flag" aria-label="우선 확인">${icon('alert',16)}</span>`:''}<span>${title}</span>${t.attached?icon('clip',15):''}</span>
    <span class="assignment"><i style="background:${colors[routeIdx]||'#8b9aa6'}"></i>${esc(t.route)}</span>
    ${full?`<span class="status ${waiting(t)?'wait':''}">${esc(t.status)}</span>`:''}
    <time>${localTime(t.time,d.today)}</time>${icon('next',16)}
  </button>`;
}
function table(d,rows,full=false){
  return `<div class="table ${full?'large':''}"><div class="columns"><span>문의 유형</span><span>문의 내용</span><span>배정</span>${full?'<span>처리 상태</span>':''}<span>접수 시간</span><span></span></div>
  ${rows.map(t=>rowHtml(t,d,full)).join('')||`<div class="empty">${icon('inbox',34)}<strong>${d.rows.length?'조건에 맞는 문의가 없습니다.':'아직 접수된 문의가 없습니다.'}</strong>${d.rows.length?button('reset','필터 초기화'):button('new','새 문의 접수','plus')}</div>`}</div>`;
}
function home(d) {
  return hero(d)+stats(d.rows)+`<div class="overview"><section class="sheet recent">
    <div class="sheet-top"><h2>최근 접수 문의</h2><button class="quiet" data-go="list" data-value="0">전체 보기 ${icon('next',16)}</button></div>
    ${table(d,d.rows.slice(0,5))}</section>${donut(d.rows)}</div>`;
}
function options(opts,selected) {
  return opts.map(o=>`<option ${selected===o?'selected':''}>${esc(o)}</option>`).join('');
}
function queue(d) {
  return `<section class="sheet queue"><div class="filter-line">
    <div class="pills">${filters.map(([label,,,test],i)=>`<button data-filter="${i}" ${i===3?`title="${handledHint}"`:''} aria-pressed="${i===+d.filter}">${label} <b>${d.rows.filter(test).length}</b></button>`).join('')}</div>
    <label class="search">${icon('search',18)}<input type="search" maxlength="250" placeholder="문의 내용 검색" aria-label="문의 내용 검색"></label>
    <label class="select"><select aria-label="배정 필터">${options(['전체 배정',...routes],d.route)}</select>${icon('down',16)}</label>
    </div><div class="results"></div></section>`;
}
function titleBar(d) {
  const names=['','문의 검토','서류 조회','운영 현황','처리 절차'];
  const newBtn=button('new','새 문의 접수','plus','primary');
  const actions=d.page===pages[1] ? (d.selected?button('list','문의 목록','list','secondary',d.filter):button('similar','유사 문의 검색','search'))+button('language','다국어 접수','language')+newBtn:
    (d.page===pages[3]?button('settings','검토함 설정','user'):'');
  const mode = d.reviewMode ? `<span class="mode" title="사용 가능한 저장 분류 응답의 사례 수">${esc(d.reviewMode)}</span>` : '';
  return `<div class="page-head"><div class="page-title"><h1>${names[pages.indexOf(d.page)]}</h1>${mode}</div><div class="actions">${actions}</div></div>`;
}
function renderDesk(root,data,send) {
  let d={filter:0,route:'',...data};
  let step=d.step||0;
  const isQueue=d.page===pages[1]&&!d.selected;
  root.innerHTML=header(d)+`<div class="wrap content">${d.page==='홈'?home(d):titleBar(d)+(isQueue?queue(d):'')}</div>`;
  const results=root.querySelector('.results');
  if(results)root.querySelector('.search input').value=d.query||'';
  function refresh() {
    if(!results)return;
    const query=root.querySelector('.search input').value.trim().toLowerCase();
    const route=root.querySelector('select').value;
    const rows=d.rows.filter(t=>filters[d.filter][3](t)&&(route==='전체 배정'||route===t.route)&&
      [t.text,t.category,t.id].some(s=>s.toLowerCase().includes(query)));
    rows.sort((a,b)=>Number(b.priority&&waiting(b))-Number(a.priority&&waiting(a)));
    const max=Math.max(1,Math.ceil(rows.length/10));
    step=Math.min(max-1,Math.max(step,0));
    results.innerHTML=table(d,rows.slice(step*10,step*10+10),true)+`<div class="pager"><span aria-live="polite">총 ${rows.length}건</span><button data-step="-1" aria-label="이전 페이지" ${step===0?'disabled':''}>${icon('back',16)}</button>${step+1} / ${max}<button data-step="1" aria-label="다음 페이지" ${step===max-1?'disabled':''}>${icon('next',16)}</button></div>`;
    root.querySelectorAll('[data-filter]').forEach(b=>b.setAttribute('aria-pressed',+b.dataset.filter===+d.filter));
  }
  root.oninput=e=>{if(e.target.matches('.search input, .select select')){step=0;refresh()}};
  root.onclick=e=>{
    const btn=e.target.closest('button');
    if(!btn)return;
    const {filter,step:increment,go,value=''}=btn.dataset;
    if(filter!=null){d.filter=+filter;step=0;refresh();return}
    if(increment){step+=+increment;refresh();return}
    if(go==='reset'){if(results){d.filter=0;root.querySelector('.search input').value='';root.querySelector('select').selectedIndex=0;refresh()}return}
    if(go)send({go,value,filter:d.filter,step,query:root.querySelector('.search input')?.value||'',route:root.querySelector('.select select')?.value||''});
  };
  refresh();
}
