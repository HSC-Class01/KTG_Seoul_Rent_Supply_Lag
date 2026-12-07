"""대시보드(dashboard/index.html) 만들기. 분석 결과를 페이지 안에 JSON으로 넣고, 그래프는 브라우저에서 SVG로 그립니다."""
import json

from common import ROOT, write_text_if_changed

OUT = ROOT / "dashboard" / "index.html"

PAGE = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>서울 월세와 착공 시차</title>
<meta name="description" content="몇 년 전 주택 착공량이 지금 서울 아파트 월세 상승률과 가장 강하게 연결되는지, 공공데이터로 매월 다시 계산하는 대시보드">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;500;600;700&display=swap">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">
<style>
  /* Layout: one column of findings → evidence → method; single light theme on drawing paper. */
  :root { --paper:#F3F1EB; --card:#FBFAF6; --ink:#1D2321; --muted:#5E6662; --rule:#D8D3C7; --green:#183D3D; --red:#9E4537; --gold:#B7832F; --blue:#3C6E91; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--paper); color:var(--ink); font-family:"IBM Plex Sans KR", system-ui, sans-serif; line-height:1.6; word-break:keep-all; }
  .wrap { max-width:1080px; margin:0 auto; padding:40px max(16px, env(safe-area-inset-left)) 64px; }
  header h1 { font-size:clamp(24px, 4vw, 34px); line-height:1.25; margin:6px 0 10px; }
  .label { font-size:12px; letter-spacing:.08em; color:var(--muted); text-transform:uppercase; margin:0; }
  .q { font-size:17px; color:var(--muted); margin:0 0 16px; max-width:760px; }
  .chips { display:flex; flex-wrap:wrap; gap:8px; margin:0; padding:0; list-style:none; }
  .chips li { border:1px solid var(--rule); background:var(--card); border-radius:999px; padding:3px 12px; font-size:13px; }
  section { margin-top:36px; }
  h2 { font-size:20px; margin:0 0 4px; }
  .sub { color:var(--muted); margin:0 0 14px; font-size:14px; }
  .cards { display:grid; grid-template-columns:repeat(auto-fit, minmax(200px, 1fr)); gap:12px; }
  .card { background:var(--card); border:1px solid var(--rule); border-radius:10px; padding:14px 16px; }
  .card .k { font-size:13px; color:var(--muted); margin:0; }
  .card .v { font-size:28px; font-weight:700; margin:2px 0; font-variant-numeric:tabular-nums; }
  .card .d { font-size:13px; color:var(--muted); margin:0; }
  .panel { background:var(--card); border:1px solid var(--rule); border-radius:10px; padding:16px; }
  .status { border-left:4px solid var(--gold); }
  svg { display:block; width:100%; height:auto; }
  .axis text, .tick { font-size:11px; fill:var(--muted); }
  .legend { display:flex; flex-wrap:wrap; gap:14px; font-size:13px; margin:8px 0 0; padding:0; list-style:none; }
  .legend i { display:inline-block; width:14px; height:3px; vertical-align:middle; margin-right:6px; }
  .ctrl { display:flex; flex-wrap:wrap; align-items:center; gap:10px; margin-bottom:8px; font-size:14px; }
  .ctrl input[type=range] { flex:1 1 220px; accent-color:var(--green); }
  .ctrl b { font-variant-numeric:tabular-nums; }
  table { width:100%; border-collapse:collapse; font-size:14px; font-variant-numeric:tabular-nums; }
  th, td { text-align:right; padding:6px 8px; border-bottom:1px solid var(--rule); }
  th:first-child, td:first-child { text-align:left; }
  thead th { color:var(--muted); font-weight:600; font-size:13px; }
  .tablewrap { overflow-x:auto; }
  .method p, .method li { max-width:780px; }
  .katex-display { overflow-x:auto; overflow-y:hidden; padding:4px 0; }
  .note { font-size:13px; color:var(--muted); }
  a { color:var(--green); }
  footer { margin-top:48px; border-top:1px solid var(--rule); padding-top:14px; font-size:13px; color:var(--muted); }
  @media (max-width:600px) { .card .v { font-size:24px; } }
</style>
</head>
<body>
<div class="wrap">
<header>
  <p class="label">Public Data Agent · Seoul Rent × Housing Starts</p>
  <h1>몇 년 전 착공이 지금의 서울 월세를 정할까</h1>
  <p class="q">주택은 착공부터 입주까지 몇 년이 걸립니다. 서울 착공량의 변화와 아파트 신규 월세의 상승률을 시차를 두고 맞대어, 둘이 가장 강하게 연결되는 시차를 매월 다시 계산합니다.</p>
  <ul class="chips" id="chips"></ul>
</header>

<section id="statusBox" hidden>
  <div class="panel status"><h2>자료 수집 중</h2><p class="sub" id="statusText"></p></div>
</section>

<section id="findings" hidden>
  <h2>결과</h2>
  <p class="sub">착공이 줄면 나중에 월세가 더 오른다는 가설이라, 상관이 가장 음(−)인 시차를 찾습니다.</p>
  <div class="cards" id="cards"></div>
</section>

<section id="overlaySec" hidden>
  <h2>착공을 시차만큼 밀어 겹쳐 보기</h2>
  <p class="sub">착공 변화율은 위아래를 뒤집어 그렸습니다. 두 선이 함께 움직일수록 '착공 감소 → 월세 상승' 관계가 강합니다.</p>
  <div class="panel">
    <div class="ctrl"><label for="lag">시차</label><input id="lag" type="range" min="0" max="72" step="1"><b id="lagText"></b></div>
    <div id="overlay"></div>
    <ul class="legend"><li><i style="background:var(--red)"></i>서울 아파트 신규 월세 상승률(전년 대비)</li><li><i style="background:var(--green)"></i>서울 착공 변화율(12개월 합, 전년 대비 · 뒤집음)</li></ul>
  </div>
</section>

<section id="ccfSec" hidden>
  <h2>시차별 상관</h2>
  <p class="sub">막대 하나가 '착공 k개월 전'과 '월세 상승률'의 상관계수입니다. 자기상관과 시차 탐색 때문에 단순 상관 크기만으로 유의성을 판단할 수 없습니다.</p>
  <div class="panel"><div id="ccf"></div>
    <ul class="legend"><li><i style="background:var(--green)"></i>착공</li><li><i style="background:var(--blue)"></i>준공</li><li><i style="background:var(--red)"></i>가장 음의 상관(착공)</li></ul>
  </div>
</section>

<section id="enhancedSec" hidden>
  <h2>서울 공급 시차 심화 검증</h2>
  <p class="sub">같은 분석 기간에서 기준금리 전년 대비 변화를 제거한 부분상관과 착공·준공의 연결을 비교합니다.</p>
  <div class="panel tablewrap"><table><thead><tr><th>검증 항목</th><th>결과</th></tr></thead><tbody id="enhancedBody"></tbody></table><div id="enhancedChart"></div></div>
  <p class="note">HAC 신뢰구간은 월별 자기상관을 12개월까지 보정한 근사치이며 시차 선택 자체를 보정하지 않습니다. 실제 검증월 금리를 이용한 조건부 추정은 미래 금리까지 예측하는 모델이 아닙니다. 정책 효과는 별도로 추정하지 않습니다.</p>
</section>
<section id="levelSec" hidden>
  <h2>서울 월세 수준과 월세 비중</h2>
  <p class="sub">신규 월세 계약의 ㎡당 환산 월세 중앙값과, 전체 전월세 계약 중 월세 계약의 비중입니다.</p>
  <div class="panel"><div id="level"></div>
    <ul class="legend"><li><i style="background:var(--red)"></i>㎡당 환산 월세(원)</li><li><i style="background:var(--gold)"></i>월세 비중</li></ul>
  </div>
</section>

<section id="guSec" hidden>
  <h2>구별 최근 값</h2>
  <p class="sub" id="guSub"></p>
  <div class="panel tablewrap"><table><thead><tr><th>구</th><th>㎡당 환산 월세</th><th>전년 대비</th><th>월세 비중</th><th>월세 계약</th></tr></thead><tbody id="guBody"></tbody></table></div>
</section>

<section class="method">
  <h2>방법</h2>
  <p>월세는 보증금이 계약마다 달라서, 보증금을 월세로 바꾼 <b>환산 월세</b>를 전용면적으로 나눠 비교합니다. 갱신 계약은 인상률 상한(5%) 때문에 시장 가격을 흐려 뺐습니다.</p>
  $$P = \frac{1}{A}\left(R + \frac{D \cdot r}{12}\right)$$
  <p class="note">\(A\): 전용면적(㎡), \(R\): 월세, \(D\): 보증금, \(r\): 전월세 전환율(설정값 <span id="rate"></span>)</p>
  <p>둘 다 꾸준히 오르는 계열은 관계가 없어도 상관이 높게 나옵니다. 그래서 수준이 아니라 <b>전년 대비 변화율</b>끼리 비교합니다.</p>
  $$g_t = \frac{P_t - P_{t-12}}{P_{t-12}}, \qquad x_t = \frac{S_t - S_{t-12}}{S_{t-12}}, \qquad k^{*} = \arg\min_{k}\ \operatorname{corr}\left(x_{t-k},\ g_t\right)$$
  <p class="note">\(S_t\): 최근 12개월 서울 주택 착공 호수 합. p값은 착공 계열과 자기상관(리듬)은 같지만 월세와는 아무 관계가 없는 가짜 계열(위상 무작위화)을 여러 번 만들어, 72개 시차 중 가장 음의 상관이 우연히 이만큼 나오는 비율로 셉니다.</p>
  <h2 style="margin-top:22px">한계</h2>
  <ul>
    <li>상관과 회귀는 인과를 증명하지 않습니다. 건설사는 월세가 오를 것 같으면 착공을 늘리기도 합니다(역인과).</li>
    <li>실거래 자료는 2021년 6월 이전에는 확정일자를 받은 계약만, 이후에는 신고 대상(보증금 6천만 원 초과 또는 월세 30만 원 초과) 계약이 중심입니다. 수집 방식이 바뀐 구간을 뺀 결과를 함께 보여 줍니다.</li>
    <li>착공 실적은 매월 잠정치로 발표되고 다음 해 9월에 확정치로 바뀝니다. 에이전트가 매번 전체 기간을 다시 받습니다.</li>
  </ul>
</section>

<footer>
  자료: 국토교통부 아파트 전월세 실거래가(공공데이터포털) · 국토교통부 주택건설실적(KOSIS) · 한국은행 기준금리(ECOS) · 한국부동산원 월세가격지수(R-ONE, 있을 때)
  · <a href="https://github.com/HSC-Class01/KTG_Seoul_Rent_Supply_Lag">저장소</a>
</footer>
</div>

<script id="data" type="application/json">__DATA__</script>
<script>
(function () {
  const D = JSON.parse(document.getElementById('data').textContent);
  const R = D.result, S = R.series || {};
  const $ = (id) => document.getElementById(id);
  const pct = (v, d = 1) => v == null ? '–' : (v * 100).toFixed(d) + '%';
  const won = (v) => v == null ? '–' : Math.round(v * 10000).toLocaleString('ko-KR') + '원';
  const ym = (m) => m ? m.replace('-', '.') : '–';
  const idx = (m) => { const [y, mo] = m.split('-').map(Number); return y * 12 + mo - 1; };
  const mon = (i) => `${Math.floor(i / 12)}-${String(i % 12 + 1).padStart(2, '0')}`;
  const NS = 'http://www.w3.org/2000/svg';
  const el = (tag, attrs, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; return e; };

  // status chips
  const inp = R.inputs || {}, cov = D.coverage || {};
  const chips = [
    `실거래 ${cov.done ?? 0}/${cov.total ?? '?'}개월 수집`,
    inp.rent_last ? `월세 ${ym(inp.rent_first)}~${ym(inp.rent_last)}` : '월세 자료 없음',
    inp.starts_last ? `착공 ${ym(inp.starts_first)}~${ym(inp.starts_last)}` : '착공 자료 없음',
    inp.rate_months ? `기준금리 ${inp.rate_months}개월` : '기준금리 없음',
  ];
  chips.forEach((t) => { const li = document.createElement('li'); li.textContent = t; $('chips').appendChild(li); });
  $('rate').textContent = pct(D.conversion_rate, 1);

  if (R.status !== 'ok') {
    $('statusBox').hidden = false;
    const reason = R.reason || '자료를 모으는 중입니다.';
    $('statusText').textContent = reason + (/[.!?]$/.test(reason) ? ' ' : '. ') + '인증키가 등록되면 매일 조금씩 과거 자료를 채우고, 다 모이면 매월 갱신합니다.';
  }

  // cards
  if (R.status === 'ok') {
    $('findings').hidden = false;
    const b = R.best, rb = R.robust, bc = R.best_completions, m = R.model, o = R.oos;
    const cards = [
      ['가장 강한 시차(착공)', `${b.lag}개월`, `약 ${(b.lag / 12).toFixed(1)}년 · r = ${b.r.toFixed(2)} · n = ${b.n}`],
      ['대리 계열 검정 p값', R.p_value == null ? '–' : R.p_value.toFixed(3), `가짜 착공 계열 ${R.params.permutations}개와 비교 · 단측`],
      ['수집 방식 변경 구간 제외', rb ? `${rb.lag}개월` : '–', rb ? `r = ${rb.r.toFixed(2)} · n = ${rb.n}` : ''],
      ['가장 강한 시차(준공)', bc ? `${bc.lag}개월` : '–', bc ? `r = ${bc.r.toFixed(2)} · n = ${bc.n}` : '준공 자료 없음'],
    ];
    if (m) cards.push(['회귀 계수(착공)', m.terms[1].coef.toFixed(3), `단순 표준오차 ${m.terms[1].se.toFixed(3)} (자기상관 미보정) · R² ${m.r2 == null ? '–' : m.r2.toFixed(2)}`]);
    if (o) cards.push(['예측 검증 오차', pct(o.mae), `${ym(o.test_first)}~${ym(o.test_last)} · 그대로 두기 ${pct(o.mae_naive)}`]);
    if (R.latest) cards.push(['최근 월세 상승률', pct(R.latest.rent_yoy), `${ym(R.latest.month)} · ㎡당 ${won(R.latest.conv_rent_m2)}`]);
    cards.forEach(([k, v, d]) => { const c = document.createElement('div'); c.className = 'card';
      c.innerHTML = `<p class="k"></p><p class="v"></p><p class="d"></p>`;
      c.children[0].textContent = k; c.children[1].textContent = v; c.children[2].textContent = d; $('cards').appendChild(c); });
  }

  // generic time chart
  function timeChart(host, lines, opts) {
    host.innerHTML = '';
    const W = 960, H = 360, L = 52, Rt = 52, T = 16, B = 34;
    const all = lines.flatMap((l) => l.points.map((p) => idx(p[0])));
    if (!all.length) { host.textContent = '그릴 자료가 아직 없습니다.'; return; }
    const x0 = Math.min(...all), x1 = Math.max(...all);
    const sx = (i) => L + (i - x0) / Math.max(1, x1 - x0) * (W - L - Rt);
    const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': opts.label });
    const axes = {};
    ['left', 'right'].forEach((side) => {
      const vals = lines.filter((l) => l.axis === side).flatMap((l) => l.points.map((p) => p[1]));
      if (!vals.length) return;
      let lo = Math.min(...vals), hi = Math.max(...vals);
      if (opts.zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
      const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
      const inv = lines.some((l) => l.axis === side && l.invert);
      axes[side] = (v) => inv ? T + (v - lo) / (hi - lo) * (H - T - B) : H - B - (v - lo) / (hi - lo) * (H - T - B);
      const fmt = opts.fmt[side];
      for (let i = 0; i <= 4; i++) {
        const v = lo + (hi - lo) * i / 4, y = axes[side](v);
        if (side === 'left') svg.appendChild(el('line', { x1: L, x2: W - Rt, y1: y, y2: y, stroke: '#D8D3C7', 'stroke-width': 1 }));
        svg.appendChild(el('text', { x: side === 'left' ? L - 6 : W - Rt + 6, y: y + 4, 'text-anchor': side === 'left' ? 'end' : 'start', class: 'tick' }, fmt(v)));
      }
      if (opts.zero && lo < 0 && hi > 0) svg.appendChild(el('line', { x1: L, x2: W - Rt, y1: axes[side](0), y2: axes[side](0), stroke: '#9AA19D', 'stroke-width': 1 }));
    });
    for (let y = Math.ceil(x0 / 12); y * 12 <= x1; y++) {
      if ((y % 2) && (x1 - x0) > 120) continue;
      svg.appendChild(el('text', { x: sx(y * 12), y: H - 12, 'text-anchor': 'middle', class: 'tick' }, String(y)));
    }
    (D.result.events || []).forEach((e, n) => { const i = idx(e.month); if (i < x0 || i > x1) return;
      svg.appendChild(el('line', { x1: sx(i), x2: sx(i), y1: T, y2: H - B, stroke: '#B7832F', 'stroke-dasharray': '3 4', 'stroke-width': 1 }));
      const right = sx(i) > W * 0.8;  // 오른쪽 끝 근처 라벨은 선 왼쪽에, 이웃한 라벨은 높이를 엇갈리게
      svg.appendChild(el('text', { x: sx(i) + (right ? -4 : 4), y: T + 10 + (n % 2) * 14, 'text-anchor': right ? 'end' : 'start', class: 'tick' }, e.label)); });
    lines.forEach((l) => { const f = axes[l.axis]; if (!f) return;
      const pts = l.points.slice().sort((a, b) => idx(a[0]) - idx(b[0]));
      let d = '', prev = null;
      pts.forEach(([m, v]) => { const i = idx(m); d += (prev !== null && i - prev === 1 ? 'L' : 'M') + sx(i).toFixed(1) + ',' + f(v).toFixed(1); prev = i; });
      svg.appendChild(el('path', { d, fill: 'none', stroke: l.color, 'stroke-width': 2, 'stroke-linejoin': 'round' })); });
    host.appendChild(svg);
  }

  const entries = (o) => Object.entries(o || {});
  // overlay with lag slider
  if (R.status === 'ok') {
    $('overlaySec').hidden = false;
    const ccfMap = new Map((R.ccf_starts || []).map((r) => [r.lag, r]));
    const slider = $('lag'); slider.max = R.params.max_lag_months; slider.value = R.best.lag;
    const draw = () => {
      const k = Number(slider.value), r = ccfMap.get(k);
      $('lagText').textContent = `${k}개월(약 ${(k / 12).toFixed(1)}년) · r = ${r ? r.r.toFixed(2) : '–'}${k === R.best.lag ? ' · 가장 강한 시차' : ''}`;
      const rentIdx = entries(S.rent_yoy).map(([m]) => idx(m));
      const lo = Math.min(...rentIdx), hi = Math.max(...rentIdx);
      // 월세 자료가 있는 기간만 그립니다(그 뒤는 아직 오지 않은 달이라 예측처럼 보이지 않게).
      const shifted = entries(S.starts_yoy).map(([m, v]) => [mon(idx(m) + k), v]).filter(([m]) => idx(m) >= lo && idx(m) <= hi);
      timeChart($('overlay'), [
        { points: entries(S.rent_yoy), color: '#9E4537', axis: 'left' },
        { points: shifted, color: '#183D3D', axis: 'right', invert: true },
      ], { label: '월세 상승률과 시차만큼 민 착공 변화율', zero: true, fmt: { left: (v) => pct(v, 0), right: (v) => pct(v, 0) } });
    };
    slider.addEventListener('input', draw); draw();
  }

  // CCF bars
  if (R.status === 'ok') {
    $('ccfSec').hidden = false;
    const W = 960, H = 300, L = 44, Rt = 12, T = 12, B = 34, maxLag = R.params.max_lag_months;
    const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': '시차별 상관계수' });
    const sx = (k) => L + k / maxLag * (W - L - Rt);
    const sy = (r) => T + (1 - r) / 2 * (H - T - B);
    [-1, -0.5, 0, 0.5, 1].forEach((r) => { svg.appendChild(el('line', { x1: L, x2: W - Rt, y1: sy(r), y2: sy(r), stroke: r === 0 ? '#9AA19D' : '#D8D3C7' }));
      svg.appendChild(el('text', { x: L - 6, y: sy(r) + 4, 'text-anchor': 'end', class: 'tick' }, r.toFixed(1))); });

    for (let k = 0; k <= maxLag; k += 12) svg.appendChild(el('text', { x: sx(k), y: H - 12, 'text-anchor': 'middle', class: 'tick' }, `${k / 12}년`));
    const bw = (W - L - Rt) / (maxLag + 1) * 0.42;
    (R.ccf_completions || []).forEach((r) => svg.appendChild(el('rect', { x: sx(r.lag) + 1, width: bw, y: Math.min(sy(0), sy(r.r)), height: Math.abs(sy(r.r) - sy(0)), fill: '#3C6E91', opacity: 0.55 })));
    (R.ccf_starts || []).forEach((r) => svg.appendChild(el('rect', { x: sx(r.lag) - bw - 1, width: bw, y: Math.min(sy(0), sy(r.r)), height: Math.abs(sy(r.r) - sy(0)), fill: r.lag === R.best.lag ? '#9E4537' : '#183D3D' })));
    $('ccf').appendChild(svg);
  }

  if (R.enhanced) {
    const e=R.enhanced, b=e.controlled_best, c=e.starts_to_completions, h=e.hac, p=e.comparison;
    $('enhancedSec').hidden=false;
    const rows=[
      ['착공 → 준공 (최대 양의 상관)',c ? c.lag+'개월 · r = '+c.r.toFixed(3)+' · n = '+c.n : '자료 부족'],
      ['금리 통제 후 착공 → 월세',b ? b.lag+'개월 · 부분상관 = '+b.r.toFixed(3)+' · n = '+b.n : '자료 부족'],
      ['착공 계수 HAC 95% 구간',h ? h.terms[1].ci95.join(' ~ ')+' (탐색적)' : '자료 부족'],
      ['검증 오차: 착공만',p ? (p.supply_only.mae*100).toFixed(2)+'%p' : '자료 부족'],
      ['검증 오차: 착공 + 금리',p ? (p.with_rate.mae*100).toFixed(2)+'%p' : '자료 부족'],
    ];
    rows.forEach(row=>{const tr=document.createElement('tr');row.forEach(v=>{const td=document.createElement('td');td.textContent=v;tr.appendChild(td)});$('enhancedBody').appendChild(tr)});
    if (e.controlled_ccf && e.controlled_ccf.length) {
      const W=960,H=250,L=48,B=30,T=12;
      const svg=el('svg',{viewBox:'0 0 960 250',role:'img','aria-label':'금리 통제 전후 시차별 상관'});
      const sx=k=>L+k/R.params.max_lag_months*(W-L-20), sy=r=>T+(1-r)/2*(H-T-B);
      [-1,-.5,0,.5,1].forEach(r=>{svg.appendChild(el('line',{x1:L,x2:W-20,y1:sy(r),y2:sy(r),stroke:'#D8D3C7'}));svg.appendChild(el('text',{x:L-6,y:sy(r)+4,'text-anchor':'end',class:'tick'},r))});
      for(let k=0;k<=R.params.max_lag_months;k+=12)svg.appendChild(el('text',{x:sx(k),y:H-8,'text-anchor':'middle',class:'tick'},k+'개월'));
      [[e.raw_ccf,'#183D3D'],[e.controlled_ccf,'#9E4537']].forEach(([rs,color])=>svg.appendChild(el('polyline',{points:rs.map(v=>sx(v.lag)+','+sy(v.r)).join(' '),fill:'none',stroke:color,'stroke-width':2})));
      $('enhancedChart').appendChild(svg);
      const legend=document.createElement('p');legend.textContent='녹색: 기존 상관 / 적색: 금리 통제 부분상관';$('enhancedChart').appendChild(legend);
    }
  }
  // level & share
  if (entries(S.rent_level).length) {
    $('levelSec').hidden = false;
    timeChart($('level'), [
      { points: entries(S.rent_level), color: '#9E4537', axis: 'left' },
      { points: entries(S.share_rent), color: '#B7832F', axis: 'right' },
    ], { label: '서울 ㎡당 환산 월세와 월세 비중', fmt: { left: (v) => won(v), right: (v) => pct(v, 0) } });
  }

  // gu table
  if ((R.gu || []).length) {
    $('guSec').hidden = false;
    $('guSub').textContent = `${ym(R.gu[0].month)} 계약 기준. 전년 같은 달 대비 상승률이 큰 순서입니다.`;
    R.gu.forEach((g) => { const tr = document.createElement('tr');
      [g.gu, won(g.conv_rent_m2), pct(g.yoy), pct(g.share_rent, 0), g.n_rent == null ? '–' : g.n_rent.toLocaleString('ko-KR')]
        .forEach((t) => { const td = document.createElement('td'); td.textContent = t; tr.appendChild(td); });
      $('guBody').appendChild(tr); });
  }
})();
</script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"
  onload="renderMathInElement(document.body,{delimiters:[{left:'$$',right:'$$',display:true},{left:'\\(',right:'\\)',display:false}]})"></script>
</body>
</html>
"""


def build(result, coverage, conversion_rate):
    payload = json.dumps({"result": result, "coverage": coverage, "conversion_rate": conversion_rate},
                         ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return write_text_if_changed(OUT, PAGE.replace("__DATA__", payload))
