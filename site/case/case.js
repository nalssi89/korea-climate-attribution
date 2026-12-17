// 2026년 12월 초 겨울장마·우박 사례 대시보드. 자료: ../data/case/case.json, maps.json, ../data/coast.json
"use strict";
const $ = (id) => document.getElementById(id);
const S = { c: null, m: null, coast: null, tab: "msl", G: {} };
const getJSON = (p) => fetch(p).then((r) => { if (!r.ok) throw new Error(p + " " + r.status); return r.json(); });
const sg = (v, nd = 1, u = "") => V.sgn(v, nd, u);
const f = (v, nd = 0) => (Number.isFinite(v) ? v.toFixed(nd) : "–");

// ---------------------------------------------------------------- 테마
const THEMES = ["", "light", "dark"], TNAME = { "": "시스템", light: "밝음", dark: "어둠" };
const setTheme = (t) => {
  if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
  try { t ? localStorage.setItem("theme", t) : localStorage.removeItem("theme"); } catch (e) { /* 저장 불가 */ }
  $("themeBtn").textContent = "테마: " + TNAME[t];
};
$("themeBtn").onclick = () => { const cur = document.documentElement.dataset.theme || ""; setTheme(THEMES[(THEMES.indexOf(cur) + 1) % 3]); if (S.c) drawAll(); };
setTheme(document.documentElement.dataset.theme || "");

// ---------------------------------------------------------------- 시각 표기 (UTC → KST)
const kst = (utc) => { const d = new Date(utc.replace(" ", "T") + ":00Z"); d.setUTCHours(d.getUTCHours() + 9); return d; };
const kLabel = (utc) => { const d = kst(utc), h = d.getUTCHours(); return `${d.getUTCMonth() + 1}.${d.getUTCDate()}` + (h === 9 ? "" : ` ${String(h).padStart(2, "0")}시`); };
const kLong = (utc) => { const d = kst(utc); return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 ${d.getUTCHours()}시`; };

// ---------------------------------------------------------------- 요약
function lead() {
  const c = S.c, o = c.obs, ch = Object.fromEntries(c.chain.map((x) => [x.key, x])), e = c.enso, ln = c.links, rr = c.regression.rn;
  const fen = rr && rr.factors.find((x) => x.key === "nino34");
  const parts = [];
  parts.push(`<p><b>${+o.start.slice(5, 7)}월 ${+o.start.slice(8)}~${+o.end.slice(8)}일 전국 강수 ${f(o.rn_total, 1)} mm</b>는 같은 날짜 평년의 ${f(o.rn_ratio)}%, 12월 한 달 평년의 ${f(o.rn_vs_dec_month)}%로 ${o.year0}년 이후 ${o.rn_rank}위다. 기온도 평년보다 ${f(o.ta_anom, 1)}℃ 높아 눈 대신 비가 왔다.</p>`);
  const why = [];
  if (ch.enso && ch.enso.ok) why.push(`열대 태평양의 강한 엘니뇨(11월 Niño3.4 ${sg(e.nino34_now)}℃)`);
  if (ch.phil && ch.phil.ok) why.push(`필리핀해 고기압성 편차(${sg(ln.phil_sea_now)} hPa, ${ln.phil_sea_rank}위)`);
  else if (ln.phil_sea_now > 0) why.push(`필리핀해 고기압성 편차(${sg(ln.phil_sea_now)} hPa)`);
  if (ch.south && ch.south.ok) why.push("그 서쪽 가장자리의 남서풍");
  if (ch.ar && ch.ar.ok) why.push("동중국해 수증기를 실어 온 ‘대기의 강’");
  if (ch.trough && ch.trough.ok) why.push("한반도·일본 위 상층 기압능과 서쪽(몽골·바이칼) 기압골 사이의 남서 기류");
  parts.push(`<p>원인 사슬: ${why.join(" → ")}. 각 고리의 수치는 아래 ‘원인 사슬 점검’에 있다.</p>`);
  if (ch.hail) parts.push(`<p>우박: ${ch.hail.ok ? "하층이 겨울답지 않게 따뜻하고 습해 대류 에너지가 커졌다" : "대류 에너지는 기준에 못 미쳤다"} (${ch.hail.value}).</p>`);
  const pw = c.pathway, mj = c.mjo;
  if (fen) parts.push(`<p><b>인자별 몫</b>(관측 편차 ${sg(rr.anomaly)} mm 기준, 5~95%): 11월 엔소 ${sg(fen.contribution)} mm(${sg(fen.lo)}~${sg(fen.hi)})` +
    (pw ? `, 그중 필리핀해 고기압을 거친 몫 ${sg(pw.indirect)} mm(${sg(pw.indirect_ci[0])}~${sg(pw.indirect_ci[1])}); 그 열흘의 실제 순환으로는 필리핀해 고기압 ${sg(pw.circ_phil)} mm, 시베리아 고기압 ${sg(pw.circ_sib)} mm` : "") +
    (mj ? `; MJO는 평균 진폭 ${f(mj.window_mean_amp, 2)}로 ${mj.window_mean_amp >= 1 ? "활발했고" : "약해"} 기대 몫 ${sg(mj.expected_rn)} mm` : "") +
    `. 11월 인자 회귀의 교차검증 R²는 ${f(rr.r2_cv, 2)}` + (rr.r2_cv < 0.3 ? "로 낮다: 느린 기후인자는 비가 오기 쉬운 배경을 만들 뿐이다." : ".") +
    (c.upper ? ` 극단을 만든 한반도·일본 상층 기압능은 ${c.upper.ridge.n}개 해 중 ${c.upper.ridge.rank}위(${sg(c.upper.ridge.sigma)}σ)였지만, 과거 이 기압능과 11월 Niño3.4의 상관은 r = ${sg(c.upper.ridge.r_nino, 2)}${Math.abs(c.upper.ridge.r_nino) < 0.29 ? "로 유의하지 않아 엘니뇨만으로는 설명되지 않는다(대기 내부 변동의 몫이 크다)" : "로 유의하다"}.</p>` : "</p>"));
  if (S.rg) { const R = S.rg, st = R.structure, p = R.attribution.plus, fc = (k) => p.factors.find((x) => x.factor === k);
    parts.push(`<p><b>500 hPa 기압능이 머문 이유</b>: 지상 기압은 평년과 같은데(${sg(st.msl, 1)} hPa) 대기층이 따뜻해져(850 hPa ${sg(st.t850, 1)}℃) 500 hPa가 ${sg(st.z500, 0)} m 높아진 상층 온난 기압능이었고, 그 ${f(100 * st.eddy / st.z500)}%가 한 곳에 멈춘 파동 성분이다. 다중회귀로 엘니뇨 ${sg(fc("nino34").contribution, 0)} m, 유럽에서 아시아 제트를 따라 온 상류 로스비파 ${sg(fc("precursor").contribution, 0)} m, 극소용돌이 약화 ${sg(fc("pv").contribution, 0)} m, 나머지 ${sg(p.residual, 0)} m는 비의 잠열·온난 이류 같은 국지 되먹임과 날씨 변동이다(교차검증 R² ${f(p.r2_cv, 2)}). 아래 ‘500 hPa 기압능’ 절 참고.</p>`); }
  if (S.r) parts.push(`<p>12월 6일 제주 우박: 이중편파 레이더의 지상우박 셀이 12:50~13:40 고산→성산으로 시속 약 ${S.r.steering ? S.r.steering.cell_kmh : "–"} km로 지나가며 남부 육지 약 <b>${f(S.r.estimate.central)} km²</b>(범위 ${f(S.r.estimate.low)}~${f(S.r.estimate.high)} km², 본섬의 ${f(S.r.estimate.frac_island)}%)를 쓸고 갔다.</p>`);
  $("lead").innerHTML = parts.join("");
}
function tiles() {
  const c = S.c, o = c.obs, s = c.series, e = c.enso, ln = c.links;
  const iw = s.times.map((t, i) => i).filter((i) => s.times[i] >= o.start);
  const imax = iw.reduce((a, i) => (s.ivt[i] > s.ivt[a] ? i : a), iw[0]);
  const zmax = Math.max(...iw.map((i) => s.tcwv_z[i]).filter(Number.isFinite));
  const hmax = (c.hail_env || []).reduce((a, h) => (!a || h.cape_max > a.cape_max ? h : a), null);
  const T = [
    ["전국 강수량", `${f(o.rn_total, 1)} mm`, `평년의 ${f(o.rn_ratio)}% · ${o.n_years}개 해 중 ${o.rn_rank}위`, "neg"],
    ["비 온 날 (1 mm 이상)", `${o.wet_days} / ${o.n_days}일`, `12월 평년 한 달 ${f(o.rn_dec_month_normal, 1)} mm`, ""],
    ["기온 편차", sg(o.ta_anom, 1, "℃"), `${sg(o.ta_sigma, 1)}σ · 높은 순 ${o.ta_rank}위`, V.cls(o.ta_anom)],
    ["수증기 수송 최대", `${f(s.ivt[imax])}`, `kg m⁻¹s⁻¹ · ${kLong(s.times[imax])}`, ""],
    ["가강수량 최대 편차", sg(zmax, 1, "σ"), "평년 1991~2020 대비", "pos"],
    ["필리핀해 해면기압", sg(ln.phil_sea_now, 1, " hPa"), `${ln.n_years + 1}개 해 중 ${ln.phil_sea_rank}위`, "pos"],
    ["11월 Niño3.4", sg(e.nino34_now, 2, "℃"), `1979년 이후 ${e.nino34_rank}위`, "pos"],
    ["우박 시 MUCAPE", hmax ? f(hmax.cape_max) : "–", hmax ? `J/kg · ${hmax.name.split("(")[0]} ${kLong(hmax.time.slice(0, 16))}` : "", ""],
  ];
  $("tiles").innerHTML = T.map(([k, v, n, cl]) => `<div class="tile"><div class="k">${k}</div><div class="v ${cl}">${v}</div><div class="n">${n}</div></div>`).join("");
  $("chain").innerHTML = c.chain.map((x) => `<div class="link ${x.ok ? "y" : "n"}"><div class="t">${x.title}</div><div class="v">${x.value}</div><span class="ok">${x.ok ? "확인" : "기준 미달"}</span></div>`).join("");
  const li = (id, a) => ($(id).innerHTML = (a || []).map((x) => `<li>${x}</li>`).join(""));
  li("sObs", c.sentences.obs); li("sMoist", c.sentences.moist); li("sCirc", c.sentences.circ); li("sHail", c.sentences.hail); li("sFac", c.sentences.factor);
  $("meta").textContent = `관측 ${o.start}~${o.end} · ERA5 ~${c.sources.era5_end.replace("T", " ")} UTC, IFS ~${c.sources.ifs_end.replace("T", " ")} UTC`;
  $("gen").textContent = `생성 ${c.generated}`;
}

// ---------------------------------------------------------------- SVG 도구
function svg(box, W, H, title) {
  box.innerHTML = "";
  const s = V.el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": title }); box.appendChild(s);
  const tip = document.createElement("div"); tip.className = "tip"; box.appendChild(tip);
  return { s, tip };
}
function showTip(tip, s, ev, html) {
  const r = s.getBoundingClientRect(); tip.innerHTML = html; tip.style.display = "block";
  tip.style.left = Math.min(ev.clientX - r.left + 10, r.width - tip.offsetWidth - 2) + "px"; tip.style.top = Math.max(ev.clientY - r.top - 40, 0) + "px";
}
function dailyChart() {
  const o = S.c.obs, d = o.days, W = 640, H = 220, m = { l: 40, r: 40, t: 24, b: 24 };
  const { s, tip } = svg($("dailyChart"), W, H, "일강수량과 기온 편차");
  const hi = Math.max(...d.map((x) => x.rn), 5) * 1.12, tmax = Math.max(4, ...d.map((x) => Math.abs(x.ta_anom))) * 1.15;
  const bw = (W - m.l - m.r) / d.length, X = (i) => m.l + (i + 0.5) * bw, Y = (v) => m.t + (1 - v / hi) * (H - m.t - m.b), YT = (v) => m.t + (0.5 - v / tmax / 2) * (H - m.t - m.b);
  for (const t of V.ticks(0, hi, 4)) { V.el("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), stroke: "var(--grid)" }, s); V.el("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end" }, s).textContent = t; }
  for (const t of V.ticks(-tmax, tmax, 4)) V.el("text", { x: W - m.r + 6, y: YT(t) + 4, fill: "var(--warm)" }, s).textContent = sg(t, 0);
  const hailDays = new Set(S.c.hail_reports.map((h) => h.kst.slice(0, 10)));
  d.forEach((x, i) => {
    const r = V.el("rect", { x: X(i) - bw * 0.36, y: Y(x.rn), width: bw * 0.72, height: Math.max(Y(0) - Y(x.rn), 0.5), rx: 2, fill: "var(--s1)" }, s);
    r.addEventListener("pointermove", (ev) => showTip(tip, s, ev, `<b>${x.date}</b><br>강수 ${f(x.rn, 1)} mm (평년 ${f(x.rn_clim, 1)})<br>기온 ${f(x.ta, 1)}℃ (편차 ${sg(x.ta_anom, 1)})<br>비 온 지점 ${f(x.wet_frac * 100)}%`));
    r.addEventListener("pointerleave", () => (tip.style.display = "none"));
    V.el("text", { x: X(i), y: H - 6, "text-anchor": "middle" }, s).textContent = `${+x.date.slice(8)}`;
    if (hailDays.has(x.date)) V.el("text", { x: X(i), y: Y(x.rn) - 4, "text-anchor": "middle", fill: "var(--warm)", "font-size": 12 }, s).textContent = "▲";
  });
  V.el("path", { d: d.map((x, i) => (i ? "L" : "M") + X(i) + " " + Y(x.rn_clim)).join(""), stroke: "var(--ink)", "stroke-dasharray": "4 3", fill: "none" }, s);
  V.el("line", { x1: m.l, x2: W - m.r, y1: YT(0), y2: YT(0), stroke: "var(--warm)", "stroke-width": 0.5, opacity: 0.6 }, s);
  V.el("path", { d: d.map((x, i) => (i ? "L" : "M") + X(i) + " " + YT(x.ta_anom)).join(""), stroke: "var(--warm)", "stroke-width": 2, fill: "none" }, s);
  d.forEach((x, i) => V.el("circle", { cx: X(i), cy: YT(x.ta_anom), r: 2.6, fill: "var(--warm)" }, s));
  V.el("text", { x: m.l, y: 13, class: "t-title" }, s).textContent = `전국 일강수량(mm, 왼쪽)·기온 편차(℃, 오른쪽) — ${+o.start.slice(5, 7)}월 일자`;
}
function yearChart() {
  const o = S.c.obs, e = S.c.enso, ys = Object.entries(o.rn_by_year).map(([y, v]) => [+y, v]), cur = +o.start.slice(0, 4);
  const en = new Set(e.el_nino_years), W = 640, H = 220, m = { l: 40, r: 10, t: 24, b: 24 };
  const { s, tip } = svg($("yearChart"), W, H, "해마다 같은 날짜 강수");
  const hi = Math.max(...ys.map((x) => x[1])) * 1.06, bw = (W - m.l - m.r) / ys.length;
  const X = (i) => m.l + (i + 0.5) * bw, Y = (v) => m.t + (1 - v / hi) * (H - m.t - m.b);
  for (const t of V.ticks(0, hi, 4)) { V.el("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), stroke: "var(--grid)" }, s); V.el("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end" }, s).textContent = t; }
  V.el("line", { x1: m.l, x2: W - m.r, y1: Y(o.rn_normal), y2: Y(o.rn_normal), stroke: "var(--ink)", "stroke-dasharray": "4 3" }, s);
  ys.forEach(([y, v], i) => {
    const col = y === cur ? "var(--warm)" : en.has(y) ? "var(--s2)" : "var(--ink-3)";
    const r = V.el("rect", { x: X(i) - bw * 0.38, y: Y(v), width: bw * 0.76, height: Math.max(Y(0) - Y(v), 0.5), fill: col, opacity: y === cur ? 1 : 0.75 }, s);
    r.addEventListener("pointermove", (ev) => showTip(tip, s, ev, `<b>${y}년</b> ${f(v, 1)} mm${en.has(y) ? " (엘니뇨 해)" : ""}`));
    r.addEventListener("pointerleave", () => (tip.style.display = "none"));
    if (y % 10 === 0 || y === cur) V.el("text", { x: X(i), y: H - 6, "text-anchor": "middle" }, s).textContent = y;
  });
  V.el("text", { x: m.l, y: 13, class: "t-title" }, s).textContent = `해마다 ${+o.start.slice(5, 7)}월 ${+o.start.slice(8)}~${+o.end.slice(8)}일 전국 강수 (mm)`;
  $("yearNote").innerHTML = `<span class="lg"><i style="background:var(--warm)"></i>${cur}년</span><span class="lg"><i style="background:var(--s2)"></i>11월 Niño3.4 ≥ +1.0℃인 해(${e.el_nino_years.length}개)</span><span class="lg"><i style="background:var(--ink-3)"></i>그 밖</span> 점선: 1991~2020 평균 ${f(o.rn_normal, 1)} mm. 엘니뇨 해 평균 ${f(e.rn_el_nino, 1)} mm, 중립 해 ${f(e.rn_neutral, 1)} mm.`;
}
function seriesCharts() {
  const s = S.c.series, dates = s.times.map(kLabel), xt = dates.filter((d) => !d.includes(" ")).filter((d, i) => i % 2 === 0);
  const bands = [];
  const ifs = s.src.map((v, i) => (v === "IFS" ? i : -1)).filter((i) => i >= 0);
  if (ifs.length) bands.push({ start: dates[ifs[0]], end: dates[ifs[ifs.length - 1]], kind: "ifs" });
  const marks = [];
  for (const h of S.c.hail_env || []) { const i = s.times.indexOf(h.time.slice(0, 16)); if (i >= 0 && !marks.some((m) => m.date === dates[i])) marks.push({ date: dates[i], label: "우박" }); }
  const thr = s.ivt.map(() => S.c.ar_threshold);
  V.lineChart($("ivtChart"), { dates, xticks: xt, bands, marks, title: "수증기 수송 IVT (kg m⁻¹s⁻¹, 한반도 상자)", nd: 0, height: 190,
    series: [{ name: "IVT", values: s.ivt, color: "var(--ar)" }, { name: "대기의 강 기준", values: thr, color: "var(--ink-3)", dash: "4 3", width: 1 }] });
  V.lineChart($("circChart"), { dates, xticks: xt, bands, marks, title: "해면기압 편차 지수 (hPa)", nd: 1, unit: "hPa", height: 190,
    series: [{ name: "필리핀해", values: s.phil_sea, color: "var(--warm)" }, { name: "동고서저", values: s.east_west, color: "var(--s4)" },
      { name: "시베리아", values: s.siberian_high, color: "var(--cool)", dash: "5 3" }] });
  V.lineChart($("upChart"), { dates, xticks: xt, bands, marks, title: "500 hPa 고도 편차 (m)", nd: 0, unit: "m", height: 190,
    series: [{ name: "한반도·일본 기압능", values: s.z500_ridge, color: "var(--warm)" }, { name: "몽골·바이칼 기압골", values: s.z500_trough, color: "var(--cool)" }] });
  V.lineChart($("tpChart"), { dates, xticks: xt, bands, marks, title: "가강수량 편차(σ)·850 hPa 기온 편차(℃)", nd: 1, height: 190,
    series: [{ name: "가강수량 σ", values: s.tcwv_z, color: "var(--s1)" }, { name: "850 hPa 기온", values: s.t850_anom, color: "var(--warm)" }] });
}

// ---------------------------------------------------------------- 지도
const SEQ = [[247, 251, 255], [205, 228, 245], [140, 197, 230], [74, 152, 201], [33, 102, 172], [37, 52, 148], [84, 39, 143]];
const SEQ_D = [[28, 34, 44], [30, 64, 96], [32, 104, 150], [50, 150, 200], [100, 190, 230], [170, 220, 245], [235, 245, 255]];
function seqColor(t) {
  const P = V.isDark() ? SEQ_D : SEQ, x = Math.max(0, Math.min(0.999, t)) * (P.length - 1), i = Math.floor(x), w = x - i;
  return P[i].map((c, k) => Math.round(c + (P[i + 1][k] - c) * w));
}
function mapDraw(canvas, o) {
  // o: {grid, box, kind:'div'|'seq', vmax, vmin, reverse, vec:{u,v,step}, points:[{lat,lon,r,fill}], boxes}
  const proj = V.rect(o.box), dpr = Math.min(window.devicePixelRatio || 1, 2), cssW = canvas.clientWidth || 360;
  const W = Math.round(cssW * dpr), H = Math.round(cssW * proj.aspect * dpr); canvas.width = W; canvas.height = H;
  const ctx = canvas.getContext("2d"), img = ctx.createImageData(W, H), px = img.data, st = 2;
  for (let y = 0; y < H; y += st) for (let x = 0; x < W; x += st) {
    const [la, lo] = proj.inv(x, y, W, H), v = V.sample(o.grid, la, lo, false);
    let c = V.isDark() ? [44, 44, 44] : [232, 232, 230];
    if (Number.isFinite(v)) c = o.kind === "seq" ? seqColor(Math.floor((v - (o.vmin || 0)) / (o.vmax - (o.vmin || 0)) * 8) / 8)
      : V.divColor(Math.round(v / o.vmax * 5) / 5, o.reverse);
    for (let yy = y; yy < Math.min(y + st, H); yy++) for (let xx = x; xx < Math.min(x + st, W); xx++) { const k = (yy * W + xx) * 4; px[k] = c[0]; px[k + 1] = c[1]; px[k + 2] = c[2]; px[k + 3] = 255; }
  }
  ctx.putImageData(img, 0, 0);
  const P = (la, lo) => proj.fwd(la, lo, W, H);
  // 해안선: 50m(85~165°E, 10~62°N) + 그 밖은 110m
  ctx.strokeStyle = V.isDark() ? "rgba(235,235,235,.8)" : "rgba(30,30,30,.8)"; ctx.lineWidth = dpr * 0.8;
  const in50 = (lo, la) => lo >= 85.5 && lo <= 164.5 && la >= 10.5 && la <= 61.5;
  for (const [key, lines] of [["50m", S.coast["50m"]], ["110m", S.coast["110m"]]]) for (const ln of lines) {
    ctx.beginPath(); let pen = false;
    for (let i = 0; i < ln.length; i += 2) {
      let lo = ln[i]; const la = ln[i + 1]; if (lo < 0) lo += 360;
      if (key === "110m" && in50(lo, la)) { pen = false; continue; }
      if (lo < o.box[2] - 2 || lo > o.box[3] + 2 || la < o.box[0] - 2 || la > o.box[1] + 2) { pen = false; continue; }
      const [x, y] = P(la, lo); pen ? ctx.lineTo(x, y) : ctx.moveTo(x, y); pen = true;
    }
    ctx.stroke();
  }
  for (const b of o.boxes || []) {
    ctx.strokeStyle = V.isDark() ? "rgba(255,255,255,.7)" : "rgba(20,20,20,.6)"; ctx.setLineDash([4 * dpr, 3 * dpr]); ctx.lineWidth = dpr;
    ctx.beginPath(); [[b[0], b[2]], [b[0], b[3]], [b[1], b[3]], [b[1], b[2]], [b[0], b[2]]].forEach(([la, lo], i) => { const [x, y] = P(la, lo); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }); ctx.stroke(); ctx.setLineDash([]);
  }
  if (o.vec) {
    const { u, v, step } = o.vec, mags = [];
    for (let i = 0; i < u.a.length; i++) if (Number.isFinite(u.a[i])) mags.push(Math.hypot(u.a[i], v.a[i]));
    mags.sort((a, b) => a - b); const ref = mags[Math.floor(mags.length * 0.97)] || 1, thr = o.vec.min ?? mags[Math.floor(mags.length * 0.4)];
    ctx.strokeStyle = ctx.fillStyle = V.isDark() ? "#f2f2f2" : "#1a1a1a"; ctx.lineWidth = dpr;
    for (let la = o.box[0] + step / 2; la < o.box[1]; la += step) for (let lo = o.box[2] + step / 2; lo < o.box[3]; lo += step) {
      const uu = V.sample(u, la, lo, false), vv = V.sample(v, la, lo, false), sp = Math.hypot(uu, vv);
      if (!Number.isFinite(sp) || sp < thr) continue;
      const [x0, y0] = P(la, lo), L = Math.min(sp / ref, 1.3) * 15 * dpr, dx = uu / sp * L, dy = -vv / sp * L;
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x0 + dx, y0 + dy); ctx.stroke();
      const a = Math.atan2(dy, dx), h = 3.5 * dpr; ctx.beginPath(); ctx.moveTo(x0 + dx, y0 + dy);
      ctx.lineTo(x0 + dx - h * Math.cos(a - 0.45), y0 + dy - h * Math.sin(a - 0.45)); ctx.lineTo(x0 + dx - h * Math.cos(a + 0.45), y0 + dy - h * Math.sin(a + 0.45)); ctx.fill();
    }
  }
  for (const p of o.points || []) {
    const [x, y] = P(p.lat, p.lon); ctx.beginPath(); ctx.arc(x, y, p.r * dpr, 0, 7); ctx.fillStyle = p.fill; ctx.fill();
    ctx.lineWidth = (p.lw || 1) * dpr; ctx.strokeStyle = p.stroke || (V.isDark() ? "#111" : "#fff"); ctx.stroke();
  }
  canvas._inv = (cx, cy) => proj.inv(cx * dpr, cy * dpr, W, H);
}
function legendBar(el, o) {
  el.innerHTML = "";
  const c = document.createElement("canvas"); c.width = 220; c.height = 12; const x = c.getContext("2d");
  for (let i = 0; i < 220; i++) { const t = i / 219; const col = o.kind === "seq" ? seqColor(Math.floor(t * 8) / 8) : V.divColor(Math.round((t * 2 - 1) * 5) / 5, o.reverse);
    x.fillStyle = `rgb(${col})`; x.fillRect(i, 0, 1, 12); }
  el.append(Object.assign(document.createElement("span"), { textContent: o.kind === "seq" ? f(o.vmin || 0) : `−${o.vmax}` }), c,
    Object.assign(document.createElement("span"), { textContent: `${o.kind === "seq" ? "" : "+"}${o.vmax} ${o.unit}` }));
  if (o.extra) el.append(Object.assign(document.createElement("span"), { innerHTML: o.extra }));
}
const EA = [0, 60, 90, 190], KR = [32.6, 39.0, 124.0, 131.2];
const MAPS = {
  msl: { name: "기압·바람: 관측 vs 엘니뇨 기대",
    L: () => ({ g: "msla", kind: "div", vmax: 8, unit: "hPa", vec: { u: "u850a", v: "v850a", step: 4 }, title: "관측: 해면기압 편차(색)·850 hPa 바람 편차(화살표)", boxes: [[10, 30, 120, 150]] }),
    R: () => ({ g: "enso_msl", kind: "div", vmax: 8, unit: "hPa", vec: { u: "enso_u850", v: "enso_v850", step: 4.5 }, title: `엘니뇨 기대: 11월 Niño3.4 회귀 × ${sg(S.c.enso.nino34_now, 2)}℃ (공간상관 ${sg(S.c.patterns.msl, 2)})`, boxes: [[10, 30, 120, 150]], t: "enso_msl_t" }) },
  rain: { name: "강수: 관측 편차 vs 엘니뇨 기대",
    L: () => ({ g: "tpa", kind: "div", vmax: 8, unit: "mm/일", reverse: true, title: "관측: 강수 편차 (mm/일, ERA5·IFS)" }),
    R: () => ({ g: "enso_tp", kind: "div", vmax: 3, unit: "mm/일", reverse: true, title: `엘니뇨 기대 강수 편차 (공간상관 ${sg(S.c.patterns.tp, 2)})`, t: "enso_tp_t" }) },
  ivt: { name: "수증기: IVT vs 가강수량",
    L: () => ({ g: "ivt", kind: "seq", vmin: 0, vmax: 500, unit: "kg m⁻¹s⁻¹", vec: { u: "ivt_u", v: "ivt_v", step: 4, min: 100 }, title: "기간 평균 수증기 수송 (색: 크기, 화살표: 방향)", boxes: [[33, 38.5, 124.5, 130]] }),
    R: () => ({ g: "tcwv", kind: "seq", vmin: 0, vmax: 50, unit: "mm", title: "기간 평균 가강수량" }) },
  upper: { name: "상층·기온",
    L: () => ({ g: "z500a", kind: "div", vmax: 120, unit: "m", title: "500 hPa 고도 편차 (빨강 = 기압능, 파랑 = 기압골)", boxes: [S.c.upper.ridge.box, S.c.upper.trough.box] }),
    R: () => ({ g: "t850a", kind: "div", vmax: 8, unit: "℃", title: "850 hPa 기온 편차" }) },
  obs: { name: "바다·관측소",
    L: () => ({ g: "ssta", kind: "div", vmax: 3, unit: "℃", title: "해수면온도 편차 (ERA5 마지막 날)" }),
    R: () => ({ g: "tp", kind: "seq", vmin: 0, vmax: 30, unit: "mm/일", box: KR, title: "관측소 강수 합계(원)·우박 보고(삼각)", stations: true }) },
};
function drawMaps() {
  $("mapTabs").innerHTML = "";
  for (const [k, v] of Object.entries(MAPS)) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = v.name; b.className = k === S.tab ? "on" : "";
    b.onclick = () => { S.tab = k; drawMaps(); }; $("mapTabs").appendChild(b);
  }
  const M = MAPS[S.tab];
  [[M.L(), "map", "mapLegend", "mapNote", "mapTip"], [M.R(), "map2", "mapLegend2", "mapNote2", "mapTip2"]].forEach(([o, cid, lid, nid, tid]) => {
    const G = S.G[o.g], box = o.box || EA, pts = [];
    let extra = "";
    if (o.stations) {
      const st = S.c.stations, mx = Math.max(...st.map((x) => x.rn));
      for (const x of st) pts.push({ lat: x.lat, lon: x.lon, r: 2.5 + 5 * Math.sqrt(x.rn / mx), fill: `rgb(${seqColor(Math.min(x.rn / 200, 1))})`, stroke: V.isDark() ? "#ddd" : "#333", lw: 0.6 });
      for (const h of S.c.hail_reports) pts.push({ lat: h.lat, lon: h.lon, r: 2 + h.cm, fill: h.cm >= 3 ? "rgba(235,70,50,.85)" : "rgba(245,180,30,.85)", lw: 1 });
      extra = `원 크기·색: 관측소 ${S.c.obs.start.slice(5)}~${S.c.obs.end.slice(5)} 강수 합계(최대 ${f(mx, 1)} mm). 주황·빨강: 우박 보고(크기 ∝ cm).`;
    }
    const vec = o.vec ? { u: S.G[o.vec.u], v: S.G[o.vec.v], step: o.vec.step, min: o.vec.min } : null;
    mapDraw($(cid), { grid: G, box, kind: o.kind, vmax: o.vmax, vmin: o.vmin, reverse: o.reverse, vec, points: pts, boxes: o.boxes });
    legendBar($(lid), { kind: o.kind, vmax: o.vmax, vmin: o.vmin, unit: o.unit, reverse: o.reverse });
    $(nid).innerHTML = `<b>${o.title}</b>` + (extra ? `<br>${extra}` : "") + (o.t ? "<br>엘니뇨 회귀 패턴: 1979~2025년 같은 날짜 창 평균 편차를 11월 Niño3.4에 회귀한 기울기 × 올해 값." : "");
    const T = o.t ? S.G[o.t] : null;
    V.hover($(cid), $(tid), (la, lo) => {
      const v = V.sample(G, la, lo, false); if (!Number.isFinite(v)) return null;
      let s = `${V.llText(la, lo)}<br><b>${f(v, o.kind === "seq" && o.vmax > 100 ? 0 : 1)} ${o.unit}</b>`;
      if (T) { const t = V.sample(T, la, lo, false); if (Number.isFinite(t)) s += `<br>t = ${f(t, 1)}${Math.abs(t) >= 2 ? " (유의)" : ""}`; }
      if (o.stations) {
        let best = null, dmin = 0.25;
        for (const x of S.c.stations) { const d = Math.hypot(x.lat - la, (x.lon - lo) * 0.8); if (d < dmin) { dmin = d; best = x; } }
        if (best) s = `<b>${best.name}</b><br>강수 합계 ${f(best.rn, 1)} mm<br>평균기온 ${f(best.ta, 1)}℃` + (best.r60 != null ? `<br>1시간 최다 ${f(best.r60, 1)} mm` : "");
        for (const h of S.c.hail_reports) if (Math.hypot(h.lat - la, (h.lon - lo) * 0.8) < 0.06) s = `<b>${h.name}</b><br>우박 약 ${h.cm} cm · ${h.kst} KST`;
      }
      return s;
    });
  });
}

// ---------------------------------------------------------------- 영향 종합
function synthesis() {
  const c = S.c, rr = c.regression.rn, pw = c.pathway, mj = c.mjo;
  if (!rr) return;
  const F = Object.fromEntries(rr.factors.map((x) => [x.key, x]));
  const other = ["pv", "ural", "bk_ice", "kor_sea_sst"].reduce((a, k) => a + (F[k] ? F[k].contribution : 0), 0);
  const rows = [{ label: "관측 편차", value: rr.anomaly, kind: "obs", note: `${c.obs.start}~${c.obs.end} 전국 강수 − 1979~2025 평균` }];
  rows.push({ label: "엔소(11월 Niño3.4)", value: F.nino34.contribution, lo: F.nino34.lo, hi: F.nino34.hi, note: "11월 인자 다중회귀" });
  if (pw) rows.push({ label: "└ 필리핀해 고기압 경유", value: pw.indirect, lo: pw.indirect_ci[0], hi: pw.indirect_ci[1], note: "경로 분해: a·b·ΔNiño3.4" });
  if (F.trend) rows.push({ label: "장기 추세", value: F.trend.contribution, lo: F.trend.lo, hi: F.trend.hi });
  rows.push({ label: "그 밖 11월 인자 합", value: other, note: "극소용돌이·우랄·해빙·한반도 주변 SST" });
  if (pw) {
    rows.push({ label: "실제 순환: 필리핀해 고기압", value: pw.circ_phil, lo: pw.circ_phil_ci[0], hi: pw.circ_phil_ci[1], note: `같은 창 순환 회귀, 교차검증 R² ${f(pw.circ_r2_cv, 2)}` });
    rows.push({ label: "실제 순환: 시베리아 고기압", value: pw.circ_sib, lo: pw.circ_sib_ci[0], hi: pw.circ_sib_ci[1] });
  }
  if (mj) rows.push({ label: "MJO 기대", value: mj.expected_rn, note: `진폭 ≥ 1인 날 ${mj.expected_days}일의 위상 합성(5일 시차)` });
  rows.push({ label: "11월 인자로 설명 안 된 몫", value: rr.residual, kind: "resid", faded: true });
  V.barChart($("synChart"), rows, { title: `전국 강수 편차 ${sg(rr.anomaly, 1)} mm에 대한 인자별 추정 (mm, 5~95%)`, unit: "mm", ml: 200 });
  $("synNote").innerHTML = "막대는 서로 다른 모형의 추정이라 더하지 않는다. <b>11월 인자</b>(엔소·추세 등)는 비가 오기 전에 알 수 있던 느린 배경, <b>실제 순환</b>은 그 열흘 동안 대기가 실제로 어땠는지로 설명한 몫이다. 두 차이가 크면 엘니뇨가 만든 배경보다 그때의 날씨 계통이 강했다는 뜻이다.";
  if (pw) {
    $("pathTable").innerHTML = `<table><tr><th>경로</th><th>계수</th><th>90% 구간</th></tr>
      <tr><td class="l">a: Niño3.4 1℃ → 필리핀해 해면기압</td><td>${sg(pw.a_nino_phil, 2)} hPa</td><td>${sg(pw.a_ci[0], 2)} ~ ${sg(pw.a_ci[1], 2)}</td></tr>
      <tr><td class="l">b: 필리핀해 1 hPa → 강수 (엔소 고정)</td><td>${sg(pw.b_phil_rn, 1)} mm</td><td>${sg(pw.b_ci[0], 1)} ~ ${sg(pw.b_ci[1], 1)}</td></tr>
      <tr><td class="l">c′: Niño3.4 1℃ → 강수 (직접)</td><td>${sg(pw.c_direct, 1)} mm</td><td>${sg(pw.c_ci[0], 1)} ~ ${sg(pw.c_ci[1], 1)}</td></tr>
      <tr><td class="l">올해 간접 기여 a·b·ΔNiño3.4</td><td>${sg(pw.indirect, 1)} mm</td><td>${sg(pw.indirect_ci[0], 1)} ~ ${sg(pw.indirect_ci[1], 1)}</td></tr>
      <tr><td class="l">올해 직접 기여 c′·ΔNiño3.4</td><td>${sg(pw.direct, 1)} mm</td><td>${sg(pw.direct_ci[0], 1)} ~ ${sg(pw.direct_ci[1], 1)}</td></tr>
      <tr><td class="l">필리핀해 편차: 엘니뇨 기대 / 실제</td><td>${sg(pw.phil_expected_from_nino, 1)} / ${sg(pw.phil_now, 1)} hPa</td><td></td></tr></table>`;
    $("pathNote").textContent = `1979~2025년 ${pw.n_years}개 해, 같은 날짜 창. ΔNiño3.4 = 올해 − 과거 평균 = ${sg(pw.nino_dev, 2)}℃. 올해 값이 과거 범위 밖이라 선형 연장의 불확실성이 크다. 부트스트랩 2000번.`;
  }
  if (mj) {
    const c5 = mj.composite.filter((x) => x.lag === 5), now = new Set(mj.window_phases);
    if (c5.length) V.barChart($("mjoChart"), c5.map((x) => ({ label: `위상 ${x.phase}${now.has(x.phase) ? " ← 올해" : ""}`, value: x.mean, faded: !now.has(x.phase),
      note: `n = ${x.n}일, 무작위보다 많을 확률 ${f(x.p_wet * 100)}%` })), { title: "MJO 위상 5일 뒤 전국 일강수 편차 (mm/일, 11.15~1.15, 진폭 ≥ 1, 1991~2025)", unit: "mm/일", ml: 120 });
    $("mjoNote").textContent = `창 기간 평균 진폭 ${f(mj.window_mean_amp, 2)} (진폭 1 이상 ${mj.strong_days}일). 기대 강수 편차 합 ${sg(mj.expected_rn, 1)} mm. 자료: ${mj.source}, ${mj.data_end}까지.`;
    $("mjoDays").innerHTML = `<div class="row" style="gap:4px">` + mj.days.map((d) => `<span class="pill" title="진폭 ${d.amp}" style="${d.amp >= 1 ? "border-color:var(--ink);color:var(--ink)" : ""}">${+d.date.slice(5, 7)}.${+d.date.slice(8)} 위상 ${d.phase} · ${d.amp.toFixed(1)}</span>`).join("") + "</div>";
  }
}

// ---------------------------------------------------------------- 기후인자
function factors() {
  const rr = S.c.regression.rn, e = S.c.enso;
  if (rr) {
    const rows = rr.factors.map((x) => ({ label: x.label, value: x.contribution, lo: x.lo, hi: x.hi, note: `11월 값 ${x.x} (표준화 ${sg(x.z, 2)}), 과거 상관 r = ${sg(x.r, 2)}` }));
    rows.push({ label: "인자 합계", value: rr.predicted, kind: "resid" }, { label: "잔차(날씨 변동 등)", value: rr.residual, kind: "resid", faded: true },
      { label: "관측 편차", value: rr.anomaly, kind: "obs" });
    V.barChart($("facChart"), rows, { title: `전국 강수 편차 ${sg(rr.anomaly, 1)} mm의 인자별 기여 (mm, 5~95%)`, unit: "mm", ml: 190 });
    $("facNote").textContent = `1979~2025년(${rr.n_years}개 해) 같은 날짜 창 전국 강수를 11월 평균 인자로 다중회귀. 막대 = 표준화 계수 × 올해 인자 값, 오차 막대 = 해 단위 부트스트랩 2000번. 한 해 빼기 교차검증 R² ${f(rr.r2_cv, 2)}: 열흘 강수는 대부분 날씨 변동이라 설명력이 낮다.`;
  }
  // 산점도
  const W = 640, H = 300, m = { l: 46, r: 12, t: 24, b: 34 }, ys = e.years, cur = +S.c.obs.start.slice(0, 4);
  const { s, tip } = svg($("scatter"), W, H, "Niño3.4와 강수");
  const xs = ys.map((y) => y.nino34), rs = ys.map((y) => y.rn);
  const x0 = Math.min(-2, ...xs) - 0.2, x1 = Math.max(...xs) + 0.4, y1 = Math.max(...rs.filter(Number.isFinite)) * 1.08;
  const X = (v) => m.l + (v - x0) / (x1 - x0) * (W - m.l - m.r), Y = (v) => m.t + (1 - v / y1) * (H - m.t - m.b);
  for (const t of V.ticks(0, y1, 4)) { V.el("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), stroke: "var(--grid)" }, s); V.el("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end" }, s).textContent = t; }
  for (const t of V.ticks(x0, x1, 6)) { V.el("line", { x1: X(t), x2: X(t), y1: m.t, y2: H - m.b, stroke: t === 0 ? "var(--ink-3)" : "var(--grid)" }, s); V.el("text", { x: X(t), y: H - m.b + 14, "text-anchor": "middle" }, s).textContent = sg(t, 1); }
  V.el("rect", { x: X(1), y: m.t, width: X(x1) - X(1), height: H - m.t - m.b, fill: "var(--s2)", opacity: 0.08 }, s);
  // 회귀선 (과거만)
  const hx = ys.filter((y) => y.year !== cur && Number.isFinite(y.rn));
  const mx = hx.reduce((a, y) => a + y.nino34, 0) / hx.length, my = hx.reduce((a, y) => a + y.rn, 0) / hx.length;
  const b = hx.reduce((a, y) => a + (y.nino34 - mx) * (y.rn - my), 0) / hx.reduce((a, y) => a + (y.nino34 - mx) ** 2, 0);
  V.el("line", { x1: X(x0), x2: X(x1), y1: Y(Math.max(0, my + b * (x0 - mx))), y2: Y(my + b * (x1 - mx)), stroke: "var(--ink-2)", "stroke-dasharray": "5 4" }, s);
  for (const y of ys) {
    if (!Number.isFinite(y.rn)) continue;
    const c = V.el("circle", { cx: X(y.nino34), cy: Y(y.rn), r: y.year === cur ? 6 : 3.5, fill: y.year === cur ? "var(--warm)" : y.nino34 >= 1 ? "var(--s2)" : "var(--ink-3)", opacity: 0.85 }, s);
    c.addEventListener("pointermove", (ev) => showTip(tip, s, ev, `<b>${y.year}년</b><br>11월 Niño3.4 ${sg(y.nino34, 2)}℃<br>강수 ${f(y.rn, 1)} mm`));
    c.addEventListener("pointerleave", () => (tip.style.display = "none"));
    if (y.year === cur || y.rn > y1 * 0.4) V.el("text", { x: X(y.nino34) + 7, y: Y(y.rn) + 4, fill: y.year === cur ? "var(--warm)" : "var(--ink-2)" }, s).textContent = y.year;
  }
  V.el("text", { x: (m.l + W - m.r) / 2, y: H - 4, "text-anchor": "middle" }, s).textContent = "11월 Niño3.4 편차 (℃)";
  V.el("text", { x: m.l, y: 13, class: "t-title" }, s).textContent = `11월 Niño3.4와 같은 날짜 전국 강수 (mm), r = ${sg(e.r_nino_rn, 2)} (1979~${cur - 1})`;
  $("scNote").textContent = `음영: 11월 Niño3.4 ≥ +1.0℃. 점선: 과거 해 회귀(기울기 ${f(b, 1)} mm/℃). 올해(${sg(e.nino34_now, 2)}℃)는 과거 범위 밖이라 회귀 연장에는 불확실성이 크다. 엘니뇨 해만큼 많은 강수가 무작위 같은 수의 해에서 나올 확률 ${f(e.p_el_nino_wetter * 100)}%.`;
}

// ---------------------------------------------------------------- 표
function tables() {
  const H = S.c.hail_env || [];
  $("hailTable").innerHTML = `<table><tr><th>지역·시각(KST)</th><th>자료</th><th>MUCAPE</th><th>500 hPa ℃ (σ)</th><th>700~500 감률 ℃/km (σ)</th><th>TT</th><th>0℃ 고도 m</th><th>850~250 시어 m/s</th><th>가강수량 mm</th><th>6시간 강수 mm</th></tr>` +
    H.map((h) => `<tr><td>${h.name.split("(")[0]} ${kLong(h.time.slice(0, 16))}</td><td>${h.src}</td><td>${f(h.cape_max)}</td><td>${f(h.t500, 1)} (${sg(h.t500_z, 1)})</td><td>${f(h.lr, 1)} (${sg(h.lr_z, 1)})</td><td>${f(h.tt)}</td><td>${f(h.frz)}</td><td>${f(h.shear)}</td><td>${f(h.tcwv)}</td><td>${f(h.tp6, 1)}</td></tr>`).join("") + "</table>";
  const NM = { msl: "해면기압 hPa", t2m: "2 m 기온 ℃", tcwv: "가강수량 mm", ivt_u: "IVT 동서 kg m⁻¹s⁻¹", ivt_v: "IVT 남북", z500: "500 hPa 고도 m", t500: "500 hPa 기온 ℃",
    t850: "850 hPa 기온 ℃", q850: "850 hPa 비습 g/kg", v850: "850 hPa 남북풍 m/s", u250: "250 hPa 동서풍 m/s", frz: "0℃ 고도 m", cape: "CAPE(ERA5) vs MUCAPE(IFS) J/kg" };
  const val = S.c.validation || [];
  $("valTable").innerHTML = val.length ? `<table><tr><th>변수</th><th>상관 r</th><th>RMSE</th><th>평균 차 (IFS−ERA5)</th></tr>` +
    val.map((v) => `<tr><td>${NM[v.var] || v.var}</td><td>${f(v.r, 3)}</td><td>${f(v.rmse, 2)}</td><td>${sg(v.bias, 2)}</td></tr>`).join("") + `</table><p class="small">${val[0].n_times}개 시각(${S.c.sources.era5_end.slice(0, 10)}), 5°S~60°N·75~195°E 0.5° 격자 전체. CAPE는 정의가 달라 상관이 낮다(크기 비교 불가).</p>` : "<p class='small'>겹치는 시각 없음</p>";
  const sc = S.c.sources;
  $("srcList").innerHTML = [
    `ERA5 (Google ARCO-ERA5 원자료 0.25°→0.5°): ~${sc.era5_end} UTC`,
    `ECMWF IFS 공개 분석장 0.25°(CC-BY-4.0): ${sc.ifs_start || "–"} ~ ${sc.ifs_end} UTC`,
    "기상청 ASOS 일자료(API 허브): 전국 62개 지점 평균, 지점 합계",
    "평년: 파이프라인 ERA5 1.5° 일평균 1991~2020(조화 평활), 가강수량·500 hPa 기온·기온감률은 WeatherBench2 ERA5 1991~2020 같은 날짜 ±7일",
    "기후인자: Niño3.4(ERA5 SST), 성층권 극소용돌이 U10 60°N, 우랄 Z500, 바렌츠-카라 해빙, 한반도 주변 해역 SST — 모두 11월 평균",
    "우박 보고: 공개 보도·제보를 모은 피해지도(근사)",
  ].map((x) => `<li>${x}</li>`).join("");
}

// ---------------------------------------------------------------- 레이더 우박 띠 (제주, 12.6)
function radar() {
  const r = S.r;
  if (!r) { $("radarHead").style.display = "none"; return; }
  const e = r.estimate, L = r.levels, tr = r.track;
  const T = [
    ["지상우박 띠 (제주 육지)", `${f(e.central)} km²`, `본섬의 ${f(e.frac_island)}% · 폭 약 ${f(e.width_km)} km`, "neg"],
    ["범위", `${f(e.low)}~${f(e.high)} km²`, "하한: 10분 화면만 · 상한: 우박위험 포함", ""],
    ["우박가능 띠 (육지)", `${f(e.possible)} km²`, "넓은 범위의 가능 영역", ""],
    ["셀 이동", r.steering ? `${r.steering.cell_kmh} km/h` : "–", r.steering ? `동북동 ${r.steering.cell_to}° · ${r.swath_len_km} km` : "", ""],
    ...(r.fields ? [["축구장 환산 (지상우박 띠)", `${r.fields.central.toLocaleString()}개`, `범위 ${r.fields.low.toLocaleString()}~${r.fields.high.toLocaleString()}개 · 105×68 m 기준`, ""],
      [`언론 '축구장 ${r.fields.media.toLocaleString()}개'`, `${r.fields.media_ha.toLocaleString()} ha`, `잠정 농작물 피해 · 띠 면적의 ${f(100 * r.fields.media_ha / (e.central * 100))}%`, ""]] : []),
    ...(r.landcover ? [["띠 안 농경지 (WorldCover)", `${r.landcover.ground.crop_ha.toLocaleString()} ha`, `띠의 ${f(r.landcover.ground.pct["농경지"], 1)}% · 나무 ${f(r.landcover.ground.pct["산림(나무)"])}%`, ""]] : []),
    ["보도 지점 검증", `${r.reports.filter((x) => x.d_ground <= 3).length} / ${r.reports.length}곳`, `지상우박 띠 3 km 안 (띠 안 ${r.reports.filter((x) => x.d_ground === 0).length}곳)`, "pos"],
  ];
  $("radarTiles").innerHTML = T.map(([k, v, n, cl]) => `<div class="tile"><div class="k">${k}</div><div class="v ${cl}">${v}</div><div class="n">${n}</div></div>`).join("");
  // 지도 (등장방형, cos 위도 보정)
  const box = [33.05, 33.62, 126.05, 127.15], el = $("radarMap"), Wd = el.clientWidth || 600, Ht = Math.round(Wd / 1.55);
  const kx = Math.cos(33.33 * Math.PI / 180), sx = Wd / ((box[3] - box[2]) * kx), sy = Ht / (box[1] - box[0]), sc = Math.min(sx, sy);
  const X = (lo) => (lo - box[2]) * kx * sc, Y = (la) => (box[1] - la) * sc;
  const path = (polys) => polys.map((pl) => "M" + pl.map(([lo, la]) => `${X(lo).toFixed(1)},${Y(la).toFixed(1)}`).join("L") + "Z").join("");
  const dark = V.isDark(), ink = dark ? "#ddd" : "#333";
  let svg = `<svg viewBox="0 0 ${Wd} ${Ht}" width="100%" role="img" aria-label="제주 레이더 우박 띠 지도">`;
  svg += `<rect width="${Wd}" height="${Ht}" fill="${dark ? "#14202b" : "#e8f1f6"}"/>`;
  svg += `<path d="${path(r.polys.island)}" fill="${dark ? "#2c3a2c" : "#f3f1e7"}" stroke="${ink}" stroke-width="1"/>`;
  svg += `<path d="${path(r.polys.possible)}" fill="rgba(255,120,40,.35)" stroke="none"/>`;
  svg += `<path d="${path(r.polys.risk)}" fill="rgba(140,40,150,.55)" stroke="none"/>`;
  svg += `<path d="${path(r.polys.ground)}" fill="rgba(90,40,20,.75)" stroke="none"/>`;
  svg += `<path d="${path(r.polys.island)}" fill="none" stroke="${dark ? "#000" : "#fff"}" stroke-width="3"/><path d="${path(r.polys.island)}" fill="none" stroke="${ink}" stroke-width="1.2"/>`;   // 해안선을 띠 위에 다시
  for (const [n, la, lo] of [["제주시", 33.50, 126.53], ["서귀포", 33.25, 126.56], ["고산", 33.29, 126.16], ["성산", 33.39, 126.88], ["한라산", 33.36, 126.53]])
    svg += `<text x="${X(lo)}" y="${Y(la)}" font-size="11" text-anchor="middle" fill="${ink}" stroke="${dark ? "#000" : "#fff"}" stroke-width="3" paint-order="stroke">${n}</text>`;
  for (const [t, ps] of Object.entries(r.polys.ground_frames)) {
    if (!ps.length) continue;
    svg += `<path d="${path(ps)}" fill="none" stroke="${dark ? "#fff" : "#111"}" stroke-width="1" stroke-dasharray="3 2"/>`;
  }
  svg += `<defs><marker id="ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0L10,5L0,10Z" fill="${dark ? "#ffd24a" : "#1a4fa0"}"/></marker></defs>`;
  svg += `<polyline points="${tr.map((p) => `${X(p.lon).toFixed(1)},${Y(p.lat).toFixed(1)}`).join(" ")}" fill="none" stroke="${dark ? "#ffd24a" : "#1a4fa0"}" stroke-width="2" marker-end="url(#ah)"/>`;
  for (const p of tr) svg += `<circle cx="${X(p.lon)}" cy="${Y(p.lat)}" r="3" fill="${dark ? "#ffd24a" : "#1a4fa0"}"/><text x="${X(p.lon)}" y="${Y(p.lat) - 7}" font-size="11" text-anchor="middle" fill="${ink}">${p.kst.slice(11)}</text>`;
  for (const h of S.c.hail_reports.filter((h) => h.lat < 34)) svg += `<circle cx="${X(h.lon)}" cy="${Y(h.lat)}" r="${1.5 + h.cm * 0.8}" fill="rgba(230,40,40,.85)" stroke="#fff" stroke-width=".8"><title>${h.name} · 약 ${h.cm} cm · ${h.kst} KST</title></circle>`;
  svg += "</svg>";
  el.innerHTML = svg;
  // 화면별 표
  $("radarTable").innerHTML = `<table><tr><th>시각(KST)</th><th>지상우박</th><th>우박위험 이상</th><th>우박가능 이상</th><th>셀 이동 km/h (방향)</th></tr>` +
    r.times.map((t, i) => {
      const p = tr.find((x) => x.kst === t);
      return `<tr><td>${t.slice(11)}</td><td>${f(L.ground.per_frame_land[i], 1)}</td><td>${f(L.risk.per_frame_land[i], 1)}</td><td>${f(L.possible.per_frame_land[i], 1)}</td>` +
        `<td>${p && p.speed_kmh ? `${p.speed_kmh} (${p.heading}°)` : "–"}</td></tr>`;
    }).join("") + `<tr><td><b>띠(보간)</b></td><td><b>${f(L.ground.swath_land)}</b></td><td>${f(L.risk.swath_land)}</td><td>${f(L.possible.swath_land)}</td><td>화면만 합치면 ${f(L.ground.snapshot_land)} km²</td></tr></table>` +
    `<p class="small">면적 단위 km², 제주 본섬 육지 안만 셌다. 표의 시각별 값은 그 순간의 면적이다.</p>`;
  $("sRadar").innerHTML = r.sentences.map((x) => `<li>${x}</li>`).join("");
  $("radarNote").innerHTML = `자료: ${r.source}. 화면의 관측 지점 ${r.georef.n_points}곳으로 지도를 맞췄다(${r.georef.projection}, 잔차 RMSE ${r.georef.rmse_km} km, 화소 ${r.georef.km_per_px} km). ` +
    `제주 본섬 면적은 ${f(r.island_area_km2)} km²로 재현됐다(참고 ${f(r.island_area_ref_km2)} km²). 10분 사이 셀이 약 15 km씩 움직여 화면 사이를 평행 이동으로 보간했다(셀 모양이 그 사이에 바뀐 것은 반영하지 못한다). 1~2화소(1 km² 미만)짜리 작은 지상우박은 해안선·글자와 구분하려고 지웠다. 한라산 부근은 산에 의한 전파 차폐로 레이더 탐지가 불완전할 수 있다. ` +
    `토지 피복: ESA WorldCover 10 m(2021, v200)을 30 m 간격으로 표본 추출해 띠 안 구성비를 구했다. 12월 5일 20~21시 남부지방 화면에서는 지상우박(검정) 영역이 거의 보이지 않고 전남 서부~광주·전북 남부에 우박가능 셀이 서남서→동북동으로 지나갔다(면적은 계산하지 않음).`;
}


// ---------------------------------------------------------------- 500 hPa 기압능 원인 (../data/case/ridge.json)
const RG = { tab: "wave", lag: 6, G: {} };
const NHB = [10, 80, 0, 240];
const RG_MAPS = {
  wave: { name: "파동열·엘니뇨",
    L: () => ({ g: "z500a", vmax: 150, unit: "m", vec: { u: "waf_x", v: "waf_y", step: 6, min: 8 }, title: "관측: 500 hPa 고도 편차(색)·250 hPa 파동활동 플럭스(화살표, Takaya-Nakamura)" }),
    R: () => ({ g: "enso_z500", vmax: 150, unit: "m", t: "enso_z500_t", title: `엘니뇨 기대: 같은 날짜 창 Z500을 (연도, 11월 Niño3.4)로 회귀한 기울기 × ${sg(S.rg.background.nino_now, 1)}℃ (동아시아 공간상관 ${sg(S.rg.background.pc_enso_ea, 2)})` }) },
  lag: { name: "과거 전형 vs 올해 (시차)", lag: true,
    L: () => ({ g: `lag${RG.lag}_reg`, vmax: 40, unit: "m/σ", title: `과거 47년 겨울(11.15~1.15): 기압능 지수 1σ일 때 ${RG.lag}일 앞선 500 hPa 고도 편차 (지연 회귀)` }),
    R: () => { const pc = S.rg.wave.pattern_corr.find((x) => x.lag === RG.lag);
      return { g: `lag${RG.lag}_now`, vmax: 150, unit: "m", title: `올해: 창(${S.rg.start.slice(5)}~${S.rg.end.slice(5)})보다 ${RG.lag}일 앞선 500 hPa 고도 편차 — 왼쪽과 공간상관 ${sg(pc.pc_dom, 2)} (유럽~중앙아시아 ${sg(pc.pc_up, 2)})` }; } },
  bg: { name: "장기 추세",
    L: () => ({ g: "trend_z500", vmax: 80, unit: "m", title: "장기 추세 몫: 같은 날짜 창 Z500의 연도 기울기 × (2026 − 2005.5)" }),
    R: () => ({ g: "z500a", vmax: 150, unit: "m", title: "관측: 500 hPa 고도 편차 (비교용)" }) },
  local: { name: "국지: 비·바다",
    L: () => ({ g: "tpa", vmax: 6, unit: "mm/일", reverse: true, title: "강수 편차 (mm/일): 응결 잠열이 기둥을 데운다" }),
    R: () => ({ g: "ssta", vmax: 3, unit: "℃", title: "해수면온도 편차 (℃)" }) },
};
function ridgeMaps() {
  $("rgTabs").innerHTML = "";
  for (const [k, v] of Object.entries(RG_MAPS)) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = v.name; b.className = k === RG.tab ? "on" : "";
    b.onclick = () => { RG.tab = k; ridgeMaps(); }; $("rgTabs").appendChild(b);
  }
  const M = RG_MAPS[RG.tab];
  $("rgLag").innerHTML = "";
  if (M.lag) for (const k of S.rg.wave.lags) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = k ? `${k}일 앞` : "같은 날"; b.className = k === RG.lag ? "on" : "";
    b.onclick = () => { RG.lag = k; ridgeMaps(); }; $("rgLag").appendChild(b);
  }
  const ridgeBox = S.rg.structure.box;
  [[M.L(), "rgMap", "rgLegend", "rgNote", "rgTip"], [M.R(), "rgMap2", "rgLegend2", "rgNote2", "rgTip2"]].forEach(([o, cid, lid, nid, tid]) => {
    const G = RG.G[o.g];
    const vec = o.vec ? { u: RG.G[o.vec.u], v: RG.G[o.vec.v], step: o.vec.step, min: o.vec.min } : null;
    const pts = [{ lat: 37.5, lon: 127, r: 3.2, fill: V.isDark() ? "#fff" : "#111" }];
    mapDraw($(cid), { grid: G, box: NHB, kind: "div", vmax: o.vmax, reverse: o.reverse, vec, points: pts, boxes: [ridgeBox] });
    legendBar($(lid), { kind: "div", vmax: o.vmax, unit: o.unit, reverse: o.reverse });
    $(nid).innerHTML = `<b>${o.title}</b>` + (o.t ? "<br>마우스를 올리면 회귀 t값(|t| ≥ 2면 유의)을 함께 보여 준다." : "") + (o.vec ? "<br>화살표는 정체 로스비파 에너지가 흘러가는 방향(크기 8 m²/s² 이상만). 점선 상자: 기압능 지수 영역." : "");
    const T = o.t ? RG.G[o.t] : null;
    V.hover($(cid), $(tid), (la, lo) => {
      const v = V.sample(G, la, lo, false); if (!Number.isFinite(v)) return null;
      let s = `${V.llText(la, lo)}<br><b>${f(v, o.unit === "m" || o.unit === "m/σ" ? 0 : 1)} ${o.unit}</b>`;
      if (T) { const t = V.sample(T, la, lo, false); if (Number.isFinite(t)) s += `<br>t = ${f(t, 1)}${Math.abs(t) >= 2 ? " (유의)" : ""}`; }
      return s;
    });
  });
}
function ridgeHov() {
  const h = S.rg.hov.v250, cv = $("rgHov"), dpr = Math.min(window.devicePixelRatio || 1, 2), cssW = cv.clientWidth || 360, cssH = Math.round(cssW * 0.78);
  cv.width = cssW * dpr; cv.height = cssH * dpr; cv.style.height = cssH + "px";
  const ctx = cv.getContext("2d"), ml = 44 * dpr, mb = 20 * dpr, mt = 18 * dpr, W = cv.width - ml - 6 * dpr, H = cv.height - mb - mt;
  const nt = h.times.length, nx = h.lon.length, vmax = 10;
  ctx.fillStyle = V.css("--bg") || "#fff"; ctx.fillRect(0, 0, cv.width, cv.height);
  for (let i = 0; i < nt; i++) for (let j = 0; j < nx; j++) {
    const v = h.v[i][j] * h.scale, [r, g, b] = V.divColor(Math.round(v / vmax * 5) / 5);
    ctx.fillStyle = `rgb(${r},${g},${b})`; ctx.fillRect(ml + j / nx * W, mt + i / nt * H, W / nx + 1, H / nt + 1);
  }
  const X = (lo) => ml + (lo - h.lon[0]) / (h.lon[nx - 1] - h.lon[0]) * W, Y = (i) => mt + i / nt * H;
  ctx.strokeStyle = V.css("--ink"); ctx.lineWidth = dpr; ctx.setLineDash([4 * dpr, 3 * dpr]);
  const b = S.rg.structure.box, i0 = h.times.indexOf(S.rg.start), i1 = h.times.indexOf(S.rg.end);
  ctx.strokeRect(X(b[2]), Y(i0), X(b[3]) - X(b[2]), Y(i1 + 1) - Y(i0)); ctx.setLineDash([]);
  ctx.fillStyle = V.css("--ink-2"); ctx.font = `${11 * dpr}px sans-serif`; ctx.textAlign = "center";
  for (const lo of [0, 30, 60, 90, 120, 150, 180, 210, 240]) ctx.fillText(lo <= 180 ? `${lo}°E` : `${360 - lo}°W`, X(lo), cv.height - 5 * dpr);
  ctx.textAlign = "right";
  h.times.forEach((t, i) => { if (i % 4 === 0 || t === S.rg.start) ctx.fillText(`${+t.slice(5, 7)}.${+t.slice(8)}`, ml - 4 * dpr, Y(i) + 9 * dpr); });
  ctx.textAlign = "left"; ctx.fillStyle = V.css("--ink"); ctx.fillText("250 hPa 남북풍 편차 (35~50°N 평균, 5일 이동평균, m/s)", ml, 13 * dpr);
  cv._inv = (cx, cy) => { const j = Math.floor((cx * dpr - ml) / W * nx), i = Math.floor((cy * dpr - mt) / H * nt); return i >= 0 && i < nt && j >= 0 && j < nx ? [i, j] : null; };
  V.hover(cv, $("rgHovTip"), (i, j) => `${h.times[i]} · ${h.lon[j]}°E<br><b>${f(h.v[i][j] * h.scale, 1)} m/s</b>`);
  legendBar($("rgHovLegend"), { kind: "div", vmax, unit: "m/s" });
  $("rgHovNote").innerHTML = "<b>시간-경도 단면</b>: 빨강(남풍)·파랑(북풍)이 번갈아 늘어선 줄이 로스비파 묶음이다. 5일 이동평균으로 하루하루 지나가는 저기압은 걸렀다. 세로로 곧게 선 줄은 제자리에 멈춘 파동, 오른쪽 아래로 이어지는 띠는 동쪽으로 전해지는 파동 에너지다. 점선 상자: 기압능 영역·기간.";
}
function ridgeYears() {
  const ys = S.rg.history.years, cur = +S.rg.end.slice(0, 4), en = new Set(S.c.enso.el_nino_years);
  const W = 640, H = 240, m = { l: 40, r: 10, t: 24, b: 24 };
  const { s, tip } = svg($("rgYears"), W, H, "해마다 같은 날짜 기압능 지수");
  const lo = Math.min(0, ...ys.map((y) => y.v)) * 1.1, hi = Math.max(...ys.map((y) => y.v)) * 1.08, bw = (W - m.l - m.r) / ys.length;
  const X = (i) => m.l + (i + 0.5) * bw, Y = (v) => m.t + (hi - v) / (hi - lo) * (H - m.t - m.b);
  for (const t of V.ticks(lo, hi, 5)) { V.el("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), stroke: t === 0 ? "var(--ink-3)" : "var(--grid)" }, s); V.el("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end" }, s).textContent = t; }
  ys.forEach((y, i) => {
    const col = y.year === cur ? "var(--warm)" : en.has(y.year) ? "var(--s2)" : "var(--ink-3)";
    const r = V.el("rect", { x: X(i) - bw * 0.38, y: Y(Math.max(0, y.v)), width: bw * 0.76, height: Math.max(Math.abs(Y(y.v) - Y(0)), 0.5), fill: col, opacity: y.year === cur ? 1 : 0.75 }, s);
    r.addEventListener("pointermove", (ev) => showTip(tip, s, ev, `<b>${y.year}년</b> ${sg(y.v, 0)} m${en.has(y.year) ? " (엘니뇨 해)" : ""}`));
    r.addEventListener("pointerleave", () => (tip.style.display = "none"));
    if (y.year % 10 === 0 || y.year === cur) V.el("text", { x: X(i), y: H - 6, "text-anchor": "middle" }, s).textContent = y.year;
  });
  V.el("text", { x: m.l, y: 13, class: "t-title" }, s).textContent = `해마다 ${S.rg.start.slice(5).replace("-", ".")}~${S.rg.end.slice(5).replace("-", ".")} 한반도·일본 500 hPa 고도 편차 (m)`;
  const h = S.rg.history;
  $("rgYearsNote").innerHTML = `<span class="lg"><i style="background:var(--warm)"></i>${cur}년</span><span class="lg"><i style="background:var(--s2)"></i>11월 Niño3.4 ≥ +1.0℃인 해</span><span class="lg"><i style="background:var(--ink-3)"></i>그 밖</span> 상자 30~45°N, 120~145°E. 평년 1991~2020 표준편차 ${f(h.base_sd)} m. 올해 ${sg(h.now, 0)} m는 ${h.n}개 해 중 ${h.rank}위(${sg(h.sigma, 1)}σ). 엘니뇨 해라고 늘 기압능이 강하지는 않았다(해마다 상관 r = ${sg(S.rg.background.r_nino, 2)}).`;
}
function ridge() {
  const R = S.rg; if (!R) return;
  $("ridgeSec").hidden = false;
  const st = R.structure, h = R.history, bg = R.background, at = R.attribution, p = at.plus, b = at.base, pr = R.wave.precursor;
  $("rgSpan").textContent = `(${R.start.slice(5).replace("-", ".")}~${R.end.slice(5).replace("-", ".")}, ERA5 1.5°, 자료 끝 ${R.data_end})`;
  const fac = (k) => p.factors.find((x) => x.factor === k);
  const T = [
    ["500 hPa 기압능", sg(st.z500, 0, " m"), `${h.n}개 해 중 ${h.rank}위 · ${sg(h.sigma, 1)}σ`, "pos"],
    ["지속", `${h.days_above} / ${h.n_days}일`, `일별 +1σ(${f(h.daily_sd)} m) 이상`, ""],
    ["지상 기압 vs 두께", `${sg(st.msl, 1)} hPa`, `1000~500 hPa 두께 ${sg(st.thickness, 0)} m · 850 hPa ${sg(st.t850, 1)}℃`, ""],
    ["정체 파동 성분", `${f(100 * st.eddy / st.z500)}%`, `${sg(st.eddy, 0)} m (북반구 평균 ${sg(st.nh_mean, 0)} m)`, ""],
    ["엘니뇨 몫", sg(fac("nino34").contribution, 0, " m"), `5~95% ${sg(fac("nino34").lo, 0)}~${sg(fac("nino34").hi, 0)} m`, "pos"],
    ["상류 파동 몫", sg(fac("precursor").contribution, 0, " m"), `${pr.lag}일 앞선 유럽~중앙아시아 패턴 · ${sg(pr.z_now, 1)}σ`, "pos"],
    ["설명력 (교차검증 R²)", f(p.r2_cv, 2), `상류 파동 지수 없이 ${f(b.r2_cv, 2)}`, ""],
    ["MJO 기대 몫", R.mjo ? sg(R.mjo.expected, 0, " m") : "–", R.mjo ? `진폭 ≥ 1인 날 ${R.mjo.used_days}일` : "", ""],
  ];
  $("rgTiles").innerHTML = T.map(([k, v, n, cl]) => `<div class="tile"><div class="k">${k}</div><div class="v ${cl}">${v}</div><div class="n">${n}</div></div>`).join("");
  const rows = p.factors.slice().sort((a, c) => Math.abs(c.contribution) - Math.abs(a.contribution))
    .map((x) => ({ label: x.factor === "precursor" ? "상류 파동 전구" : x.label, value: x.contribution, lo: x.lo, hi: x.hi, note: `표준화 값 ${sg(x.z, 2)}` }));
  rows.push({ label: "인자 합계", value: p.predicted, kind: "resid" }, { label: "잔차(국지 되먹임·날씨)", value: p.residual, kind: "resid", faded: true },
    { label: "관측 편차", value: p.observed, kind: "obs" });
  V.barChart($("rgBars"), rows, { title: `500 hPa 기압능 ${sg(p.observed, 0)} m의 인자별 기여 (m, 5~95%)`, unit: "m", ml: 170 });
  $("rgBarsNote").textContent = `대시보드와 같은 인자(추세·우랄블로킹·극소용돌이·엔소·바렌츠-카라 해빙, 같은 시차)에 '상류 파동 전구 지수'(${pr.lag}일 앞선 유럽~중앙아시아 Z500을 과거 지연 회귀 패턴에 투영)를 더했다. 학습은 올해를 뺀 ${p.n_years}개 해의 같은 날짜 ±21일 10일 창(${p.n}개 표본), 오차 막대는 해 단위 부트스트랩. 교차검증 R² ${f(p.r2_cv, 2)}(상류 지수 없이 ${f(b.r2_cv, 2)}).`;
  V.barChart($("rgDecomp"), [
    { label: "북반구 평균 상승", value: st.nh_mean, note: "0~90°N 전체 평균 Z500 편차: 대기 전체가 따뜻해진 몫" },
    { label: "위도대 추가", value: st.zonal_minus_nh, note: "30~45°N 동서평균 − 북반구 평균" },
    { label: "정체 파동 성분", value: st.eddy, note: "동서평균에서 벗어난 부분" },
    { label: "= 500 hPa 편차", value: st.z500, kind: "obs" },
    { label: "1000 hPa 고도(지상)", value: st.z1000, kind: "resid", note: `해면기압 ${sg(st.msl, 2)} hPa ÷ ρg` },
    { label: "1000~500 hPa 두께", value: st.thickness, note: "기둥 평균 기온에 비례" },
    { label: "250 hPa 편차", value: st.z250, kind: "resid", note: "위로 갈수록 커지는 상층 기압능" },
  ], { title: "기압능 분해 (m): 어디서 왔나, 어느 높이인가", unit: "m", ml: 150 });
  $("rgDecompNote").textContent = `위 네 줄: 공간 분해(북반구 평균 + 위도대 + 파동 = 상자 편차). 아래 세 줄: 연직 구조. 지상 고도가 ${sg(st.z1000, 0)} m뿐이라 500 hPa 기압능은 두께, 곧 대기층의 따뜻함으로 생겼다. 지상 고기압이 아니어서 그 아래로 저기압·전선이 지나며 비가 계속될 수 있었다.`;
  ridgeMaps(); ridgeHov(); ridgeYears();
  $("sRidge").innerHTML = R.sentences.map((x) => `<li>${x}</li>`).join("");
}

function drawAll() { tiles(); lead(); dailyChart(); yearChart(); seriesCharts(); drawMaps(); synthesis(); factors(); tables(); radar(); ridge(); }
(async () => {
  try {
    [S.c, S.m, S.coast, S.r] = await Promise.all([getJSON("../data/case/case.json"), getJSON("../data/case/maps.json"), getJSON("../data/coast.json"),
      getJSON("../data/case/radar_hail.json").catch(() => null)]);
    for (const [k, g] of Object.entries(S.m)) S.G[k] = V.decode(g);
    S.rg = await getJSON("../data/case/ridge.json").catch(() => null);
    if (S.rg) for (const [k, g] of Object.entries(S.rg.grids)) RG.G[k] = V.decode(g);
    drawAll();
    let rt; addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { drawMaps(); radar(); if (S.rg) { ridgeMaps(); ridgeHov(); } }, 200); });
  } catch (e) { console.error(e); $("meta").textContent = "자료를 불러오지 못했습니다: " + e.message; }
})();
