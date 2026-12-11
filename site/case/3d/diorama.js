// 2026년 12월 초 겨울장마·우박 3D 모식도 (three.js r128).
// 모든 장(기압, 바람, 수증기 수송, 강수, 대류 에너지, 상층 고도 편차, 제트)은 6시간 ERA5·IFS 자료에서 읽는다.
// 자료: ../../data/case/frames.json(격자 프레임), ../../data/case/case.json(수치·문장). 단일 파일판은 window.EMBED에 넣는다.
(function () {
"use strict";
const $ = (id) => document.getElementById(id);
if (!window.THREE) { $("load").textContent = "3D 라이브러리를 불러오지 못했습니다."; return; }
const BASE = window.CASE_BASE || "../../data/case/";

/* ---------------- 좌표: 100~190°E, 5°S~55°N 을 18×12 블록으로 ---------------- */
const LON0 = 145, LAT0 = 25, K = 0.2, W0 = 100, E0 = 190, S0 = -5, N0 = 55;
const X = (lo) => (lo - LON0) * K, Z = (la) => -(la - LAT0) * K;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const sstep = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
const rnd = (a, b) => a + Math.random() * (b - a);

/* ---------------- 잡음 ---------------- */
function hash(i, j) { let h = (Math.imul(i, 374761393) + Math.imul(j, 668265263)) | 0; h = Math.imul(h ^ (h >>> 13), 1274126177); return ((h ^ (h >>> 16)) >>> 0) / 4294967296; }
function vnoise(x, y) { const i = Math.floor(x), j = Math.floor(y); let fx = x - i, fy = y - j; fx = fx * fx * (3 - 2 * fx); fy = fy * fy * (3 - 2 * fy);
  const a = hash(i, j), b = hash(i + 1, j), c = hash(i, j + 1), d = hash(i + 1, j + 1); return a + (b - a) * fx + (c - a) * fy + (a - b - c + d) * fx * fy; }
function fbm(x, y, o) { let s = 0, a = 0.5, n = 0; for (let k = 0; k < o; k++) { s += a * vnoise(x, y); n += a; x *= 2.03; y *= 2.03; a *= 0.5; } return s / n; }

/* ---------------- 격자 해독 (src/export.py grid, pack=True) ---------------- */
function decode(g, square) {
  const bin = atob(g.b64), u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  const q = g.dtype === "i1" ? new Int8Array(u8.buffer) : new Int16Array(u8.buffer), fill = g.dtype === "i1" ? -128 : -32768;
  const a = new Float32Array(q.length), off = g.offset || 0;
  for (let i = 0; i < q.length; i++) { if (q[i] === fill) { a[i] = NaN; continue; } const v = q[i] * g.scale + off; a[i] = square ? v * v : v; }
  return { lat0: g.lat0, dlat: g.dlat, nlat: g.nlat, lon0: g.lon0, dlon: g.dlon, nlon: g.nlon, a };
}
function sampleArr(G, arr, lat, lon) {
  const fi = (lat - G.lat0) / G.dlat, fj = (lon - G.lon0) / G.dlon;
  const i0 = Math.floor(fi), j0 = Math.floor(fj);
  if (i0 < 0 || j0 < 0 || i0 >= G.nlat - 1 || j0 >= G.nlon - 1) {
    const i = clamp(Math.round(fi), 0, G.nlat - 1), j = clamp(Math.round(fj), 0, G.nlon - 1); return arr[i * G.nlon + j];
  }
  const di = fi - i0, dj = fj - j0, W = G.nlon, k = i0 * W + j0;
  const v00 = arr[k], v01 = arr[k + 1], v10 = arr[k + W], v11 = arr[k + W + 1];
  if (!(v00 === v00 && v01 === v01 && v10 === v10 && v11 === v11)) { const c = [v00, v01, v10, v11].filter((v) => v === v); return c.length ? c[0] : NaN; }
  return v00 * (1 - di) * (1 - dj) + v01 * (1 - di) * dj + v10 * di * (1 - dj) + v11 * di * dj;
}

/* ---------------- three.js ---------------- */
const canvas = $("c");
let renderer;
try { renderer = new THREE.WebGLRenderer({ canvas, antialias: true }); } catch (e) { $("load").textContent = "이 기기에서 WebGL을 사용할 수 없습니다."; return; }
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x05080f);
scene.fog = new THREE.Fog(0x05080f, 26, 60);
const camera = new THREE.PerspectiveCamera(44, 1, 0.05, 200);
scene.add(new THREE.AmbientLight(0xffffff, 0.62));
const dl = new THREE.DirectionalLight(0xffffff, 0.78); dl.position.set(-4, 10, 5); scene.add(dl);
const SUN = new THREE.Vector3(-0.45, 0.8, 0.4).normalize();
function resize() { const w = innerWidth, h = innerHeight; renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); }
addEventListener("resize", resize); resize();

/* ---------------- 간단한 궤도 조작 (OrbitControls 대신, cdnjs 단일 파일만 쓰기 위해) ---------------- */
const ctl = { target: new THREE.Vector3(), th: 0, ph: 0.9, r: 14, tth: 0, tph: 0.9, tr: 14, tt: new THREE.Vector3() };
function setView(lon, lat, r, th, ph, now) {
  ctl.tt.set(X(lon), 0.2, Z(lat)); ctl.tr = r; ctl.tth = th; ctl.tph = ph;
  if (now) { ctl.target.copy(ctl.tt); ctl.r = r; ctl.th = th; ctl.ph = ph; }
}
function updCam() {
  const k = 0.12;
  ctl.target.lerp(ctl.tt, k); ctl.r += (ctl.tr - ctl.r) * k; ctl.th += (ctl.tth - ctl.th) * k; ctl.ph += (ctl.tph - ctl.ph) * k;
  const s = Math.sin(ctl.ph);
  camera.position.set(ctl.target.x + ctl.r * s * Math.sin(ctl.th), ctl.target.y + ctl.r * Math.cos(ctl.ph), ctl.target.z + ctl.r * s * Math.cos(ctl.th));
  camera.lookAt(ctl.target);
}
(function controls() {
  const pts = new Map(); let mode = null, last = null, pinch0 = 0;
  const pan = (dx, dy) => {
    const f = ctl.tr * 0.0016, c = Math.cos(ctl.tth), s = Math.sin(ctl.tth);
    ctl.tt.x += (-dx * c - dy * s) * f; ctl.tt.z += (dx * s - dy * c) * f;
    ctl.tt.x = clamp(ctl.tt.x, -10, 10); ctl.tt.z = clamp(ctl.tt.z, -7, 7);
  };
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]);
    mode = pts.size === 2 ? "two" : (e.button === 2 || e.shiftKey ? "pan" : "rot"); last = [e.clientX, e.clientY];
    if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch0 = Math.hypot(a[0] - b[0], a[1] - b[1]); last = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; }
    hideHint();
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!pts.has(e.pointerId)) return; pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (mode === "two" && pts.size === 2) {
      const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]), m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      if (pinch0 > 0) ctl.tr = clamp(ctl.tr * pinch0 / d, 2.2, 34); pinch0 = d;
      pan(m[0] - last[0], m[1] - last[1]); last = m; return;
    }
    const dx = e.clientX - last[0], dy = e.clientY - last[1]; last = [e.clientX, e.clientY];
    if (mode === "rot") { ctl.tth -= dx * 0.005; ctl.tph = clamp(ctl.tph - dy * 0.004, 0.12, 1.42); } else if (mode === "pan") pan(dx, dy);
  });
  const up = (e) => { pts.delete(e.pointerId); mode = pts.size === 1 ? "rot" : null; if (pts.size === 1) last = [...pts.values()][0]; };
  canvas.addEventListener("pointerup", up); canvas.addEventListener("pointercancel", up);
  canvas.addEventListener("wheel", (e) => { e.preventDefault(); ctl.tr = clamp(ctl.tr * Math.exp(e.deltaY * 0.0012), 2.2, 34); hideHint(); }, { passive: false });
})();
let hintShown = false;
function hideHint() { $("hint").style.opacity = 0; }

/* ---------------- 상태 ---------------- */
const layers = { sst: true, pres: true, wind: true, moist: true, prec: true, conv: true, upper: false, jet: false, overlay: "none" };
let D = null, CASE = null, T = 0, tNow = 0, playing = false, speed = 1, clock = 0, windK = 1;
const F = {};          // 프레임별 해독 격자
const cur = {};        // 현재 시각(보간) 장
let G1 = null;         // 1° 격자 정보

/* ---------------- 자료 ---------------- */
async function loadAll() {
  if (window.EMBED) return window.EMBED;
  const [fr, cs] = await Promise.all([fetch(BASE + "frames.json").then((r) => r.json()), fetch(BASE + "case.json").then((r) => r.json())]);
  return { frames: fr, case: cs, mask: "mask.png" };
}
function loadMask(src) {
  return new Promise((res, rej) => {
    const im = new Image(); im.onload = () => {
      const c = document.createElement("canvas"); c.width = im.width; c.height = im.height;
      const x = c.getContext("2d"); x.drawImage(im, 0, 0);
      const d = x.getImageData(0, 0, im.width, im.height).data, m = new Uint8Array(im.width * im.height);
      for (let i = 0; i < m.length; i++) m[i] = d[i * 4] > 127 ? 1 : 0;
      res({ w: im.width, h: im.height, m });
    }; im.onerror = rej; im.src = src;
  });
}

/* ---------------- 지형·바다 ---------------- */
const TW = 541, TH = 361;     // 1/6° 지형 격자
let landT, elevT, shelfT;     // 지형 격자 값
function terrainY(lon, lat) {
  const fj = clamp((lon - W0) / (E0 - W0) * (TW - 1), 0, TW - 1.001), fi = clamp((N0 - lat) / (N0 - S0) * (TH - 1), 0, TH - 1.001);
  const j = Math.floor(fj), i = Math.floor(fi), dj = fj - j, di = fi - i, k = i * TW + j;
  return elevT[k] * (1 - di) * (1 - dj) + elevT[k + 1] * (1 - di) * dj + elevT[k + TW] * di * (1 - dj) + elevT[k + TW + 1] * di * dj;
}
function landAt(lon, lat) {
  const j = clamp(Math.round((lon - W0) / (E0 - W0) * (TW - 1)), 0, TW - 1), i = clamp(Math.round((N0 - lat) / (N0 - S0) * (TH - 1)), 0, TH - 1);
  return landT[i * TW + j];
}
function boxBlur(src, w, h, r) {
  const a = new Float32Array(src.length), b = new Float32Array(src.length), n = 2 * r + 1;
  for (let y = 0; y < h; y++) { let acc = 0; for (let k = -r; k <= r; k++) acc += src[y * w + clamp(k, 0, w - 1)];
    for (let x = 0; x < w; x++) { a[y * w + x] = acc / n; acc += src[y * w + Math.min(w - 1, x + r + 1)] - src[y * w + Math.max(0, x - r)]; } }
  for (let x = 0; x < w; x++) { let acc = 0; for (let k = -r; k <= r; k++) acc += a[clamp(k, 0, h - 1) * w + x];
    for (let y = 0; y < h; y++) { b[y * w + x] = acc / n; acc += a[Math.min(h - 1, y + r + 1) * w + x] - a[Math.max(0, y - r) * w + x]; } }
  return b;
}
function buildTerrain(mask, orog) {
  const MW = mask.w, MH = mask.h;
  landT = new Float32Array(TW * TH); elevT = new Float32Array(TW * TH);
  const cov = new Float32Array(TW * TH), orogV = new Float32Array(TW * TH);
  for (let i = 0; i < TH; i++) for (let j = 0; j < TW; j++) {
    const cx = j / (TW - 1) * (MW - 1), cy = i / (TH - 1) * (MH - 1); let s = 0, n = 0, mx = 0;
    for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) {
      const x = clamp(Math.round(cx + dx), 0, MW - 1), y = clamp(Math.round(cy + dy), 0, MH - 1), v = mask.m[y * MW + x]; s += v; n++; if (v) mx = 1;
    }
    cov[i * TW + j] = Math.max(s / n, mx * 0.45);
    const lat = N0 - i / (TH - 1) * (N0 - S0), lon = W0 + j / (TW - 1) * (E0 - W0);
    orogV[i * TW + j] = Math.max(0, sampleArr(orog, orog.a, lat, lon));
  }
  const prox = boxBlur(boxBlur(cov, TW, TH, 6), TW, TH, 6);
  shelfT = prox;
  for (let k = 0; k < TW * TH; k++) {
    const L = sstep(0.25, 0.55, cov[k]); landT[k] = L;
    const i = Math.floor(k / TW), j = k % TW, o = orogV[k];
    const rough = (fbm(j * 0.09, i * 0.09, 4) - 0.5) * 0.03 * sstep(150, 1500, o);
    const land = 0.025 + 0.36 * Math.pow(o / 6000, 0.75) + rough + 0.008 * fbm(j * 0.3, i * 0.3, 2);
    const sea = -0.012 - 0.5 * Math.pow(clamp((0.5 - prox[k]) * 2.2, 0, 1), 0.85);   // 해안에서 0으로 이어지게(벽이 생기지 않게)
    elevT[k] = sea + (land - sea) * L;
  }
  // 위성풍 텍스처
  const cw = 1080, ch = 720, cv = document.createElement("canvas"); cv.width = cw; cv.height = ch;
  const cx = cv.getContext("2d"), img = cx.createImageData(cw, ch), px = img.data;
  for (let y = 0; y < ch; y++) for (let x = 0; x < cw; x++) {
    const lat = N0 - y / (ch - 1) * (N0 - S0), lon = W0 + x / (cw - 1) * (E0 - W0);
    const fj = x / (cw - 1) * (TW - 1), fi = y / (ch - 1) * (TH - 1), k = Math.round(fi) * TW + Math.round(fj);
    const L = landT[k], o = orogV[k], n = fbm(x * 0.02, y * 0.02, 3), n2 = fbm(x * 0.08 + 9, y * 0.08, 2);
    // 위도대별 겨울 식생: 열대 짙은 녹색 → 화남 녹색 → 화북·만주 갈색 → 시베리아 흑갈색
    const trop = sstep(26, 16, lat), mid = sstep(40, 30, lat) * (1 - trop);
    let r = 120 * (1 - trop) + 40 * trop, g = 105 * (1 - trop) + 92 * trop, b = 78 * (1 - trop) + 50 * trop;
    r = r * (1 - mid * 0.4) + mid * 0.4 * 70; g = g * (1 - mid * 0.4) + mid * 0.4 * 100; b = b * (1 - mid * 0.4) + mid * 0.4 * 58;
    const dry = sstep(0.6, 1, fbm(lon * 0.08 + 3, lat * 0.08, 3)) * sstep(36, 42, lat) * sstep(118, 100, lon);   // 고비·황토고원
    r += dry * 70; g += dry * 48; b += dry * 20;
    const hi = sstep(1500, 4500, o); r = r * (1 - hi) + 150 * hi; g = g * (1 - hi) + 140 * hi; b = b * (1 - hi) + 128 * hi;
    const snow = sstep(4300, 5600, o) * (0.6 + 0.4 * n2) + sstep(47, 55, lat) * 0.35;
    r = r * (1 - snow) + 236 * snow; g = g * (1 - snow) + 240 * snow; b = b * (1 - snow) + 246 * snow;
    const sh = 0.82 + 0.36 * n;
    const sr = 18 + 50 * shelfT[k], sg = 52 + 90 * shelfT[k], sb = 80 + 70 * shelfT[k];       // 바다 밑
    const o4 = (y * cw + x) * 4;
    px[o4] = clamp((r * sh) * L + sr * (1 - L), 0, 255); px[o4 + 1] = clamp((g * sh) * L + sg * (1 - L), 0, 255);
    px[o4 + 2] = clamp((b * sh) * L + sb * (1 - L), 0, 255); px[o4 + 3] = 255;
  }
  cx.putImageData(img, 0, 0);
  const tex = new THREE.CanvasTexture(cv); tex.anisotropy = 4;
  const geo = new THREE.PlaneGeometry(18, 12, TW - 1, TH - 1); geo.rotateX(-Math.PI / 2);
  const pos = geo.attributes.position;
  for (let k = 0; k < pos.count; k++) pos.setY(k, elevT[k]);
  geo.computeVertexNormals();
  const mesh = new THREE.Mesh(geo, new THREE.MeshLambertMaterial({ map: tex }));
  scene.add(mesh);
  // 디오라마 옆면과 바닥
  const sideM = new THREE.MeshLambertMaterial({ color: 0x3b3026 });
  const base = new THREE.Mesh(new THREE.BoxGeometry(18.02, 0.2, 12.02), sideM); base.position.y = -0.95; scene.add(base);
  // 옆면(수층) 네 장: 윗면이 바다 면과 겹쳐 깜빡이지 않게 옆면만 둔다
  const wallM = new THREE.MeshLambertMaterial({ color: 0x0c2a44, transparent: true, opacity: 0.6, side: THREE.DoubleSide });
  for (const [w, x, z, ry] of [[18, 0, 6, 0], [18, 0, -6, 0], [12, 9, 0, Math.PI / 2], [12, -9, 0, Math.PI / 2]]) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, 0.86), wallM); m.position.set(x, -0.43, z); m.rotation.y = ry; scene.add(m);
  }
  const shadow = new THREE.Mesh(new THREE.PlaneGeometry(26, 20), new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0.35 }));
  shadow.rotation.x = -Math.PI / 2; shadow.position.y = -1.06; scene.add(shadow);
  return geo;
}

let oceanMat;
function buildOcean(ssta) {
  // 깊이·육지 텍스처
  const w = TW, h = TH, d = new Uint8Array(w * h * 4);
  for (let i = 0; i < h; i++) for (let j = 0; j < w; j++) {
    const ti = Math.round(i / (h - 1) * (TH - 1)), tj = Math.round(j / (w - 1) * (TW - 1)), k = ti * TW + tj;
    const lat = N0 - i / (h - 1) * (N0 - S0), lon = W0 + j / (w - 1) * (E0 - W0);
    const sa = sampleArr(ssta, ssta.a, lat, lon);
    const o = (i * w + j) * 4;
    d[o] = clamp(255 * (1 - shelfT[k] * 1.4), 0, 255); d[o + 1] = clamp(landT[k] * 255, 0, 255);
    d[o + 2] = sa === sa ? clamp(128 + sa * 40, 0, 255) : 128; d[o + 3] = 255;
  }
  const dt = new THREE.DataTexture(d, w, h, THREE.RGBAFormat); dt.magFilter = THREE.LinearFilter; dt.minFilter = THREE.LinearFilter; dt.flipY = false; dt.needsUpdate = true;
  oceanMat = new THREE.ShaderMaterial({
    transparent: true,
    uniforms: { t: { value: 0 }, dep: { value: dt }, sun: { value: SUN }, sstOn: { value: 1 }, rough: { value: 0.5 }, fogC: { value: new THREE.Color(0x05080f) } },
    vertexShader: `uniform float t,rough;varying vec2 vUv;varying vec3 vN,vW;
      float wv(vec2 p,vec2 d,float f,float s){return sin(dot(p,d)*f+t*s);}
      void main(){vUv=uv;vec3 p=position;vec2 q=p.xz;float a=0.012+0.02*rough;
        float h=a*(wv(q,vec2(1.,.3),6.,1.3)+.7*wv(q,vec2(-.4,1.),9.,1.7)+.5*wv(q,vec2(.7,-.7),13.,2.1)+.3*wv(q,vec2(-.9,-.2),21.,2.9));
        float dx=a*(cos(dot(q,vec2(1.,.3))*6.+t*1.3)*6.+.7*cos(dot(q,vec2(-.4,1.))*9.+t*1.7)*9.*-.4+.5*cos(dot(q,vec2(.7,-.7))*13.+t*2.1)*13.*.7);
        float dz=a*(cos(dot(q,vec2(1.,.3))*6.+t*1.3)*6.*.3+.7*cos(dot(q,vec2(-.4,1.))*9.+t*1.7)*9.+.5*cos(dot(q,vec2(.7,-.7))*13.+t*2.1)*13.*-.7);
        p.y+=h;vN=normalize(vec3(-dx,1.,-dz));vec4 w=modelMatrix*vec4(p,1.);vW=w.xyz;gl_Position=projectionMatrix*viewMatrix*w;}`,
    fragmentShader: `uniform sampler2D dep;uniform vec3 sun,fogC;uniform float sstOn;varying vec2 vUv;varying vec3 vN,vW;
      void main(){vec4 d=texture2D(dep,vec2(vUv.x,1.-vUv.y));if(d.g>.5)discard;
        vec3 shallow=vec3(.10,.42,.52),deep=vec3(.02,.09,.22);vec3 c=mix(shallow,deep,d.r);
        float sa=(d.b-.5)*2.;c+=sstOn*(sa>0.?vec3(.55,.12,.02)*sa:vec3(.02,.15,.45)*sa*-1.)*.75;
        vec3 v=normalize(cameraPosition-vW);float fr=pow(1.-max(dot(v,vN),0.),3.);c=mix(c,vec3(.55,.65,.8),fr*.5);
        vec3 hh=normalize(v+sun);c+=pow(max(dot(vN,hh),0.),90.)*.7;
        float foam=smoothstep(.75,.95,1.-d.r);c=mix(c,vec3(.85,.92,.95),foam*.25);
        float fd=smoothstep(26.,60.,length(vW-cameraPosition));c=mix(c,fogC,fd);
        gl_FragColor=vec4(c,.93);}`,
  });
  const geo = new THREE.PlaneGeometry(18, 12, 240, 160); geo.rotateX(-Math.PI / 2);
  const m = new THREE.Mesh(geo, oceanMat); m.position.y = 0.0; m.renderOrder = 1; scene.add(m);
}

/* ---------------- 장 덮개(기온 편차·해면기압 편차·강수), 구름, 500 hPa 면 ---------------- */
let ovTex, ovData, ovMat, cloudTex, cloudData, cloudMat, upperGeo, upperMat;
function buildOverlay(terrGeo) {
  ovData = new Uint8Array(G1.nlon * G1.nlat * 4);
  ovTex = new THREE.DataTexture(ovData, G1.nlon, G1.nlat, THREE.RGBAFormat); ovTex.magFilter = THREE.LinearFilter; ovTex.minFilter = THREE.LinearFilter;
  ovMat = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false,
    uniforms: { tex: { value: ovTex }, mode: { value: 0 } },
    vertexShader: `varying vec2 vUv;void main(){vUv=uv;vec3 p=position;p.y=max(p.y,0.)+(p.y>0.005?.025:.075);gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.);}`,
    fragmentShader: `uniform sampler2D tex;uniform float mode;varying vec2 vUv;
      void main(){vec4 d=texture2D(tex,vec2(vUv.x,1.-vUv.y));if(d.a<.5)discard;float v=(d.r-.5)*2.;vec3 c;float a;
        if(mode<1.5){c=v>0.?mix(vec3(1.),vec3(.86,.16,.12),min(v*1.4,1.)):mix(vec3(1.),vec3(.12,.36,.86),min(-v*1.4,1.));a=smoothstep(.06,.5,abs(v))*.72;}
        else{float p=d.r;c=mix(vec3(.45,.85,.55),vec3(.15,.35,.95),smoothstep(.2,.6,p));c=mix(c,vec3(.75,.2,.85),smoothstep(.65,.95,p));a=smoothstep(.04,.18,p)*.78;}
        gl_FragColor=vec4(c,a);}`,
  });
  const g = terrGeo.clone();
  const m = new THREE.Mesh(g, ovMat); m.renderOrder = 3; m.visible = false; scene.add(m); ovMat.userData.mesh = m;
  // 구름 (6시간 강수와 대류 에너지로 두께 결정)
  cloudData = new Uint8Array(G1.nlon * G1.nlat * 4);
  cloudTex = new THREE.DataTexture(cloudData, G1.nlon, G1.nlat, THREE.RGBAFormat); cloudTex.magFilter = THREE.LinearFilter; cloudTex.minFilter = THREE.LinearFilter;
  cloudMat = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, uniforms: { tex: { value: cloudTex }, t: { value: 0 } },
    vertexShader: `varying vec2 vUv;varying vec3 vW;void main(){vUv=uv;vec4 w=modelMatrix*vec4(position,1.);vW=w.xyz;gl_Position=projectionMatrix*viewMatrix*w;}`,
    fragmentShader: `uniform sampler2D tex;uniform float t;varying vec2 vUv;varying vec3 vW;
      float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
      float n(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+vec2(1,1)),f.x),f.y);}
      void main(){vec4 d=texture2D(tex,vec2(vUv.x,1.-vUv.y));vec2 q=vW.xz*3.;float nn=.55*n(q+t*.15)+.3*n(q*2.3-t*.1)+.15*n(q*5.);
        float a=smoothstep(.05,.55,d.r)*smoothstep(.25,.75,nn+d.r*.4);vec3 c=mix(vec3(.96),vec3(.55,.6,.68),d.r);gl_FragColor=vec4(c,a*.82);}`,
  });
  const cg = new THREE.PlaneGeometry(18, 12, 1, 1); cg.rotateX(-Math.PI / 2);
  const cm = new THREE.Mesh(cg, cloudMat); cm.position.y = 0.78; cm.renderOrder = 6; scene.add(cm); cloudMat.userData.mesh = cm;
  // 500 hPa 고도 편차 면: 기압골은 아래로 처진다
  upperGeo = new THREE.PlaneGeometry(18, 12, G1.nlon - 1, G1.nlat - 1); upperGeo.rotateX(-Math.PI / 2);
  upperGeo.setAttribute("color", new THREE.BufferAttribute(new Float32Array(upperGeo.attributes.position.count * 4), 4));
  upperMat = new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, side: THREE.DoubleSide });
  const um = new THREE.Mesh(upperGeo, upperMat); um.position.y = 1.3; um.renderOrder = 7; scene.add(um); upperMat.userData.mesh = um;
}
function updOverlay() {
  const n = G1.nlon * G1.nlat, mode = layers.overlay;
  ovMat.userData.mesh.visible = mode !== "none";
  if (mode !== "none") {
    for (let k = 0; k < n; k++) {
      let v, ok = true;
      if (mode === "t850a") v = cur.t850a[k] / 10; else if (mode === "msla") v = cur.msla[k] / 12; else v = Math.sqrt(Math.max(cur.tp6[k], 0) / 30);
      if (!(v === v)) { ok = false; v = 0; }
      ovData[k * 4] = mode === "tp6" ? clamp(v * 255, 0, 255) : clamp(128 + v * 127, 0, 255); ovData[k * 4 + 3] = ok ? 255 : 0;
    }
    ovTex.needsUpdate = true; ovMat.uniforms.mode.value = mode === "tp6" ? 2 : 1;
  }
  cloudMat.userData.mesh.visible = layers.prec;
  for (let k = 0; k < n; k++) {
    const p = cur.tp6[k]; cloudData[k * 4] = clamp(Math.sqrt(Math.max(p, 0) / 12) * 255, 0, 255); cloudData[k * 4 + 3] = 255;
  }
  cloudTex.needsUpdate = true;
  upperMat.userData.mesh.visible = layers.upper;
  if (layers.upper) {
    const pos = upperGeo.attributes.position, col = upperGeo.attributes.color;
    for (let k = 0; k < n; k++) {
      const a = cur.z500a[k] || 0; pos.setY(k, clamp(a / 200, -1.2, 1.2) * 0.45);
      const t = clamp(a / 180, -1, 1);
      if (t < 0) col.setXYZW(k, 0.3 + 0.35 * (1 + t), 0.5 + 0.3 * (1 + t), 1.0, 0.22 + 0.55 * -t);
      else col.setXYZW(k, 1.0, 0.55 + 0.3 * (1 - t), 0.4 + 0.4 * (1 - t), 0.18 + 0.4 * t);
    }
    pos.needsUpdate = true; col.needsUpdate = true;
  }
}

/* ---------------- 등압선 (지표면에 그린다) ---------------- */
let isoLines, isoLabels = [];
function marching(arr, nl, nw, lev) {
  const seg = [], V = (i, j) => arr[i * nw + j];
  for (let i = 0; i < nl - 1; i++) for (let j = 0; j < nw - 1; j++) {
    const a = V(i, j), b = V(i, j + 1), c = V(i + 1, j + 1), d = V(i + 1, j);
    if (!(a === a && b === b && c === c && d === d)) continue;
    const idx = (a > lev ? 8 : 0) | (b > lev ? 4 : 0) | (c > lev ? 2 : 0) | (d > lev ? 1 : 0);
    if (idx === 0 || idx === 15) continue;
    const e = [[i, j + (lev - a) / (b - a)], [i + (lev - b) / (c - b), j + 1], [i + 1, j + (lev - d) / (c - d)], [i + (lev - a) / (d - a), j]];
    const tbl = { 1: [[3, 2]], 2: [[2, 1]], 3: [[3, 1]], 4: [[0, 1]], 5: [[3, 0], [2, 1]], 6: [[0, 2]], 7: [[3, 0]], 8: [[3, 0]], 9: [[0, 2]], 10: [[0, 1], [3, 2]], 11: [[0, 1]], 12: [[3, 1]], 13: [[2, 1]], 14: [[3, 2]] }[idx];
    for (const [p, q] of tbl) seg.push(e[p], e[q]);
  }
  return seg;
}
function buildIso() {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(60000 * 3), 3));
  g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(60000 * 3), 3));
  isoLines = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.85 }));
  isoLines.renderOrder = 4; scene.add(isoLines);
}
function updIso() {
  isoLines.visible = layers.pres; isoLabels.forEach((s) => (s.visible = layers.pres));
  if (!layers.pres) return;
  const p = isoLines.geometry.attributes.position, c = isoLines.geometry.attributes.color;
  let n = 0;
  for (let lev = 976; lev <= 1052; lev += 4) {
    const seg = marching(cur.msl, G1.nlat, G1.nlon, lev), hi = lev > 1013;
    const col = hi ? [1, 0.45 + 0.3 * (1 - (lev - 1013) / 40), 0.4] : [0.45, 0.7, 1];
    for (const [i, j] of seg) {
      if (n >= 60000) break;
      const lat = G1.lat0 + i * G1.dlat, lon = G1.lon0 + j * G1.dlon;
      p.setXYZ(n, X(lon), Math.max(terrainY(lon, lat), 0) + 0.035, Z(lat)); c.setXYZ(n, col[0], col[1], col[2]); n++;
    }
  }
  isoLines.geometry.setDrawRange(0, n); p.needsUpdate = true; c.needsUpdate = true;
  // 고·저기압 중심 (반경 5° 안 극값, 주변 평균과 3 hPa 이상 차이)
  isoLabels.forEach((s) => scene.remove(s)); isoLabels = [];
  const A = cur.msl, nl = G1.nlat, nw = G1.nlon, R = 5, placed = [];
  for (let i = R; i < nl - R; i++) for (let j = R; j < nw - R; j++) {
    const v = A[i * nw + j]; if (!(v === v)) continue;
    let isMax = true, isMin = true, s = 0, m = 0;
    for (let a = -R; a <= R && (isMax || isMin); a++) for (let b = -R; b <= R; b++) {
      const w = A[(i + a) * nw + j + b]; if (!(w === w)) continue; if (w > v) isMax = false; if (w < v) isMin = false; s += w; m++;
    }
    const mean = s / m;
    const latC = G1.lat0 + i * G1.dlat, lonC = G1.lon0 + j * G1.dlon;
    if (placed.some(([a, b]) => Math.abs(a - latC) < 8 && Math.abs(b - lonC) < 10)) continue;
    if ((isMax && v - mean > 3) || (isMin && mean - v > 3)) {
      const lat = G1.lat0 + i * G1.dlat, lon = G1.lon0 + j * G1.dlon;
      const sp = label((isMax ? "H " : "L ") + Math.round(v), isMax ? "#ff8a6b" : "#7fc4ff", 26, true);
      sp.position.set(X(lon), Math.max(terrainY(lon, lat), 0) + 0.32, Z(lat)); scene.add(sp); isoLabels.push(sp); placed.push([lat, lon]);
    }
  }
}

/* ---------------- 글자 ---------------- */
const labelCache = new Map();
function label(text, color = "#e8eef7", size = 22, bold = false) {
  const key = text + color + size;
  let tex = labelCache.get(key);
  const c = document.createElement("canvas"), x = c.getContext("2d"), f = `${bold ? 700 : 600} ${size * 2}px -apple-system,"Apple SD Gothic Neo","Noto Sans KR",sans-serif`;
  x.font = f; const w = Math.ceil(x.measureText(text).width) + 24, h = size * 2 + 20;
  if (!tex) {
    c.width = w; c.height = h; x.font = f; x.textBaseline = "middle"; x.lineWidth = 6; x.strokeStyle = "rgba(5,8,15,.85)";
    x.strokeText(text, 12, h / 2); x.fillStyle = color; x.fillText(text, 12, h / 2);
    tex = new THREE.CanvasTexture(c); tex.userData = { w, h }; labelCache.set(key, tex);
  }
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, transparent: true, sizeAttenuation: false }));
  const s = 0.00052; sp.scale.set(tex.userData.w * s, tex.userData.h * s, 1); sp.renderOrder = 20;
  return sp;
}
function staticLabels() {
  const L = [["한반도", 127.8, 37.6, "#ffffff", 24], ["서해", 124.0, 36.0, "#9fd8ff", 20], ["동해", 131.5, 39.0, "#9fd8ff", 20], ["동중국해", 125.5, 29.5, "#9fd8ff", 20],
    ["필리핀해", 133, 18, "#9fd8ff", 22], ["일본", 138.5, 36.8, "#ffffff", 20], ["중국", 112, 33, "#ffffff", 22], ["적도", 104, 0.6, "#8ea0b8", 16], ["제주도", 126.5, 32.8, "#d7e3f4", 15],
    ["울릉도·독도", 131.3, 37.7, "#d7e3f4", 13], ["태평양", 165, 25, "#9fd8ff", 24]];
  for (const [t, lo, la, c, s] of L) { const sp = label(t, c, s); sp.position.set(X(lo), Math.max(terrainY(lo, la), 0) + 0.2, Z(la)); scene.add(sp); }
}
let dynLabels = {};
function dynLabel(key, text, color, lon, lat, y, show) {
  let o = dynLabels[key];
  if (!o || o.text !== text) { if (o) scene.remove(o.sp); const sp = label(text, color, 18, true); scene.add(sp); o = dynLabels[key] = { sp, text }; }
  o.sp.position.set(X(lon), y, Z(lat)); o.sp.visible = show;
}

/* ---------------- 입자: 850 hPa 바람, 수증기 수송, 제트 ---------------- */
function makeTrails(n, color, opacity) {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 6), 3));
  g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(n * 6), 3));
  const m = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity, blending: THREE.AdditiveBlending, depthWrite: false }));
  m.renderOrder = 8; scene.add(m);
  const P = { n, lon: new Float32Array(n), lat: new Float32Array(n), age: new Float32Array(n), life: new Float32Array(n), mesh: m, color };
  for (let i = 0; i < n; i++) { P.lon[i] = rnd(W0, E0); P.lat[i] = rnd(S0, N0); P.life[i] = rnd(2, 6); P.age[i] = rnd(0, P.life[i]); }
  return P;
}
let PW, PM, PJ;
function stepTrails(P, uK, vK, scale, yOf, colorOf, spawn, dt) {
  const pos = P.mesh.geometry.attributes.position, col = P.mesh.geometry.attributes.color;
  for (let i = 0; i < P.n; i++) {
    P.age[i] += dt;
    let lo = P.lon[i], la = P.lat[i];
    let u = sampleArr(G1, cur[uK], la, lo), v = sampleArr(G1, cur[vK], la, lo);
    if (P.age[i] > P.life[i] || lo < W0 || lo > E0 || la < S0 || la > N0 || !(u === u) || !spawn.ok(lo, la, u, v)) {
      const s = spawn.pick(); P.lon[i] = s[0]; P.lat[i] = s[1]; P.age[i] = 0; P.life[i] = rnd(2.5, 6);
      pos.setXYZ(2 * i, 0, -50, 0); pos.setXYZ(2 * i + 1, 0, -50, 0); continue;
    }
    const cl = Math.cos(la * Math.PI / 180), k = scale * dt * windK;
    const nlo = lo + u * k / Math.max(cl, 0.3), nla = la + v * k;
    P.lon[i] = nlo; P.lat[i] = nla;
    const sp = Math.hypot(u, v), tl = Math.min(0.9, 0.08 + sp * 0.012) / K;
    const y = yOf(nlo, nla), fade = Math.min(1, P.age[i] * 2, (P.life[i] - P.age[i]) * 2);
    pos.setXYZ(2 * i, X(nlo), y, Z(nla)); pos.setXYZ(2 * i + 1, X(nlo - u / sp * tl * 0.2), y, Z(nla - v / sp * tl * 0.2));
    const c = colorOf(sp, u, v); col.setXYZ(2 * i, c[0] * fade, c[1] * fade, c[2] * fade); col.setXYZ(2 * i + 1, 0, 0, 0);
  }
  pos.needsUpdate = true; col.needsUpdate = true;
}
const anywhere = { ok: () => true, pick: () => [rnd(W0, E0), rnd(S0, N0)] };
let ivtCDF = null, jetCDF = null;
function cdfFrom(fn) {
  const n = G1.nlat * G1.nlon, w = new Float32Array(n); let s = 0;
  for (let k = 0; k < n; k++) { const v = fn(k); w[k] = s += v > 0 && v === v ? v : 0; }
  return { w, s };
}
function pickCDF(c) {
  if (!c || c.s <= 0) return [rnd(W0, E0), rnd(S0, N0)];
  const r = Math.random() * c.s; let lo = 0, hi = c.w.length - 1;
  while (lo < hi) { const m = (lo + hi) >> 1; if (c.w[m] < r) lo = m + 1; else hi = m; }
  const i = Math.floor(lo / G1.nlon), j = lo % G1.nlon;
  return [G1.lon0 + (j + rnd(-0.5, 0.5)) * G1.dlon, G1.lat0 + (i + rnd(-0.5, 0.5)) * G1.dlat];
}

/* ---------------- 강수 입자: 비, 눈, 우박 / 대류 탑 ---------------- */
let rainP, snowP, hailM, towerSprites = [], puffTex, precCDF = null, hailCDF = null;
function buildPrecip() {
  const n = 3500, g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 6), 3));
  rainP = { n, mesh: new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color: 0x8fd0ff, transparent: true, opacity: 0.55 })), x: new Float32Array(n), y: new Float32Array(n), z: new Float32Array(n), g: new Float32Array(n), v: new Float32Array(n) };
  rainP.mesh.renderOrder = 9; scene.add(rainP.mesh);
  const ns = 1200, gs = new THREE.BufferGeometry(); gs.setAttribute("position", new THREE.BufferAttribute(new Float32Array(ns * 3), 3));
  snowP = { n: ns, mesh: new THREE.Points(gs, new THREE.PointsMaterial({ color: 0xffffff, size: 0.045, transparent: true, opacity: 0.9 })), x: new Float32Array(ns), y: new Float32Array(ns), z: new Float32Array(ns), g: new Float32Array(ns), ph: new Float32Array(ns) };
  scene.add(snowP.mesh);
  const nh = 500;
  hailM = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(0.022, 1), new THREE.MeshLambertMaterial({ color: 0xf4fbff, emissive: 0x334455 }), nh);
  hailM.userData = { n: nh, x: new Float32Array(nh), y: new Float32Array(nh), z: new Float32Array(nh), g: new Float32Array(nh), v: new Float32Array(nh) };
  hailM.renderOrder = 10; scene.add(hailM);
  for (let i = 0; i < n; i++) rainP.y[i] = -10; for (let i = 0; i < ns; i++) snowP.y[i] = -10; for (let i = 0; i < nh; i++) hailM.userData.y[i] = -10;
  // 구름 퍼프 텍스처
  const c = document.createElement("canvas"); c.width = c.height = 128; const x = c.getContext("2d");
  for (let k = 0; k < 14; k++) { const r = rnd(18, 40), cx = rnd(r, 128 - r), cy = rnd(r, 128 - r), gr = x.createRadialGradient(cx, cy, 0, cx, cy, r);
    gr.addColorStop(0, "rgba(255,255,255,.55)"); gr.addColorStop(1, "rgba(255,255,255,0)"); x.fillStyle = gr; x.beginPath(); x.arc(cx, cy, r, 0, 7); x.fill(); }
  puffTex = new THREE.CanvasTexture(c);
}
function precipKind(lon, lat) {
  const t = sampleArr(G1, cur.t850, lat, lon), h = terrainY(lon, lat);
  return t < -3 || (t < 0 && h > 0.15) ? "snow" : "rain";
}
function stepPrecip(dt) {
  const on = layers.prec;
  rainP.mesh.visible = snowP.mesh.visible = on; hailM.visible = layers.conv;
  const rp = rainP.mesh.geometry.attributes.position, sp = snowP.mesh.geometry.attributes.position;
  for (let i = 0; i < rainP.n; i++) {
    if (rainP.y[i] < rainP.g[i]) {
      if (!on || Math.random() > 0.35) { rp.setXYZ(2 * i, 0, -50, 0); rp.setXYZ(2 * i + 1, 0, -50, 0); continue; }
      const [lo, la] = pickCDF(precCDF); if (precipKind(lo, la) !== "rain") continue;
      rainP.x[i] = X(lo); rainP.z[i] = Z(la); rainP.y[i] = rnd(0.55, 0.78); rainP.g[i] = Math.max(terrainY(lo, la), 0); rainP.v[i] = rnd(1.1, 1.6);
    }
    rainP.y[i] -= rainP.v[i] * dt;
    rp.setXYZ(2 * i, rainP.x[i], rainP.y[i], rainP.z[i]); rp.setXYZ(2 * i + 1, rainP.x[i] + 0.008, rainP.y[i] + 0.06, rainP.z[i]);
  }
  rp.needsUpdate = true;
  for (let i = 0; i < snowP.n; i++) {
    if (snowP.y[i] < snowP.g[i]) {
      if (!on || Math.random() > 0.3) { sp.setXYZ(i, 0, -50, 0); continue; }
      const [lo, la] = pickCDF(precCDF); if (precipKind(lo, la) !== "snow") continue;
      snowP.x[i] = X(lo); snowP.z[i] = Z(la); snowP.y[i] = rnd(0.5, 0.75); snowP.g[i] = Math.max(terrainY(lo, la), 0); snowP.ph[i] = rnd(0, 6);
    }
    snowP.y[i] -= 0.16 * dt; snowP.ph[i] += dt * 2;
    sp.setXYZ(i, snowP.x[i] + Math.sin(snowP.ph[i]) * 0.02, snowP.y[i], snowP.z[i]);
  }
  sp.needsUpdate = true;
  const H = hailM.userData, mt = new THREE.Matrix4();
  for (let i = 0; i < H.n; i++) {
    if (H.y[i] < H.g[i]) {
      if (!layers.conv || !hailCDF || hailCDF.s <= 0 || Math.random() > 0.25) { mt.makeTranslation(0, -50, 0); hailM.setMatrixAt(i, mt); continue; }
      const [lo, la] = pickCDF(hailCDF);
      H.x[i] = X(lo) + rnd(-0.08, 0.08); H.z[i] = Z(la) + rnd(-0.08, 0.08); H.y[i] = rnd(0.9, 1.4); H.g[i] = Math.max(terrainY(lo, la), 0) + 0.01; H.v[i] = rnd(1.4, 2.1);
    }
    H.y[i] -= H.v[i] * dt; mt.makeTranslation(H.x[i], H.y[i], H.z[i]); hailM.setMatrixAt(i, mt);
  }
  hailM.instanceMatrix.needsUpdate = true;
}
function updTowers() {
  towerSprites.forEach((s) => scene.remove(s)); towerSprites = [];
  if (!layers.conv) return;
  const cand = [];
  for (let i = 0; i < G1.nlat; i++) for (let j = 0; j < G1.nlon; j++) {
    const k = i * G1.nlon + j, c = cur.cape[k], p = cur.tp6[k];
    if (c >= 500 && p >= 1) cand.push([c * Math.min(p, 10), i, j, c]);
  }
  cand.sort((a, b) => b[0] - a[0]);
  const used = [];
  for (const [, i, j, c] of cand) {
    if (used.length >= 26) break;
    if (used.some(([a, b]) => Math.abs(a - i) < 2.5 && Math.abs(b - j) < 2.5)) continue;
    used.push([i, j]);
    const lat = G1.lat0 + i * G1.dlat, lon = G1.lon0 + j * G1.dlon, top = 0.75 + 0.75 * Math.sqrt(Math.min(c, 3000) / 3000), base = Math.max(terrainY(lon, lat), 0) + 0.25;
    const nP = 5;
    for (let q = 0; q <= nP; q++) {
      const y = base + (top - base) * q / nP, s = 0.22 + 0.08 * q + (q === nP ? 0.35 : 0);
      const m = new THREE.SpriteMaterial({ map: puffTex, transparent: true, depthWrite: false, opacity: q === nP ? 0.8 : 0.65, color: q === nP ? 0xffffff : 0xdfe6ee });
      const sp = new THREE.Sprite(m); sp.position.set(X(lon) + rnd(-0.04, 0.04), y, Z(lat) + rnd(-0.04, 0.04)); sp.scale.set(s * (q === nP ? 2.2 : 1), s * (q === nP ? 0.8 : 1), 1);
      sp.renderOrder = 11; scene.add(sp); towerSprites.push(sp);
    }
  }
}

/* ---------------- 우박 보고 지점 ---------------- */
let hailMarks = [];
function buildHailMarks() {
  for (const h of CASE.hail_reports || []) {
    const g = new THREE.Group(), y = Math.max(terrainY(h.lon, h.lat), 0) + 0.02;
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.035, 0.05 + h.cm * 0.012, 24), new THREE.MeshBasicMaterial({ color: h.cm >= 3 ? 0xff5a3c : h.cm >= 2 ? 0xffd84a : 0x9fe07a, transparent: true, side: THREE.DoubleSide, depthTest: false }));
    ring.rotation.x = -Math.PI / 2; g.add(ring); g.position.set(X(h.lon), y, Z(h.lat)); g.renderOrder = 15; scene.add(g);
    const tUTC = new Date(h.kst.replace(" ", "T") + ":00+09:00").getTime();
    hailMarks.push({ g, ring, tUTC, h });
  }
  // 대표 글자 2개 (지역별 최대)
  // 지역(제주 33.6°N 남쪽 / 그 밖)별 최대 크기 글자
  const grp = [["호남", (h) => h.lat > 34, 126.4, 35.75, "#ffd84a"], ["제주", (h) => h.lat <= 34, 126.6, 32.95, "#ff8a6b"]];
  hailMarks.lab = grp.map(([n, fn, lo, la, c]) => {
    const hs = (CASE.hail_reports || []).filter(fn); if (!hs.length) return null;
    const m = hs.reduce((a, h) => (h.cm > a.cm ? h : a));
    return { sp: label(`${n} 우박 최대 약 ${m.cm} cm · ${+m.kst.slice(5, 7)}.${+m.kst.slice(8, 10)} ${+m.kst.slice(11, 13)}시`, c, 16, true), lon: lo, lat: la };
  }).filter(Boolean);
  for (const l of hailMarks.lab) { l.sp.position.set(X(l.lon), 0.3, Z(l.lat)); scene.add(l.sp); }
}
function updHailMarks(tms) {
  for (const m of hailMarks) {
    const dh = Math.abs(tms - m.tUTC) / 3.6e6, a = sstep(9, 2, dh);
    m.g.visible = a > 0.02; m.ring.material.opacity = a * (0.6 + 0.4 * Math.sin(clock * 5));
    const s = 1 + 0.4 * Math.sin(clock * 4); m.ring.scale.set(s, s, s);
  }
  if (hailMarks.lab) for (const l of hailMarks.lab) {
    const near = hailMarks.filter((m) => Math.abs(m.h.lat - l.lat) < 1.6).some((m) => Math.abs(tms - m.tUTC) / 3.6e6 < 6);
    l.sp.visible = near && layers.conv;
  }
}

/* ---------------- 시간 보간 ---------------- */
const KEYS = ["msl", "u850", "v850", "ivt_u", "ivt_v", "tp6", "cape", "t850a", "z500a", "u250", "v250", "msla", "t500", "t850"];
let lastField = -1;
function setFields(t) {
  const i0 = Math.floor(clamp(t, 0, T - 1)), i1 = Math.min(i0 + 1, T - 1), f = clamp(t, 0, T - 1) - i0, n = G1.nlat * G1.nlon;
  for (const k of KEYS) {
    if (!F[k]) continue;
    const a = F[k].a, o = cur[k] || (cur[k] = new Float32Array(n));
    for (let q = 0; q < n; q++) { const x = a[i0 * n + q], y = a[i1 * n + q]; o[q] = x === x && y === y ? x + (y - x) * f : x; }
  }
  if (!cur.t850) cur.t850 = cur.t850a;
}
function refresh(force) {
  const key = Math.round(tNow * 8);   // 1/8 프레임(45분)마다 무거운 갱신
  if (!force && key === lastField) return;
  lastField = key;
  setFields(tNow);
  updOverlay(); updIso(); updTowers();
  ivtCDF = cdfFrom((k) => { const m = Math.hypot(cur.ivt_u[k], cur.ivt_v[k]); return m >= 200 ? m - 150 : 0; });
  jetCDF = cdfFrom((k) => { const m = Math.hypot(cur.u250[k], cur.v250[k]); return m >= 45 ? m - 40 : 0; });
  precCDF = cdfFrom((k) => (cur.tp6[k] >= 0.3 ? Math.min(cur.tp6[k], 15) : 0));
  hailCDF = cdfFrom((k) => (cur.cape[k] >= 800 && cur.tp6[k] >= 2 ? Math.sqrt(cur.cape[k]) * Math.min(cur.tp6[k], 10) : 0));
  updDyn(); updHud();
}

/* ---------------- 동적 글자: 필리핀해 고기압성 편차, 대기의 강, 상층 기압골, 제트 ---------------- */
function argmaxBox(arr, s, n, w, e, sign) {
  let best = -Infinity, bi = 0, bj = 0;
  for (let i = 0; i < G1.nlat; i++) { const la = G1.lat0 + i * G1.dlat; if (la < s || la > n) continue;
    for (let j = 0; j < G1.nlon; j++) { const lo = G1.lon0 + j * G1.dlon; if (lo < w || lo > e) continue;
      const v = arr[i * G1.nlon + j] * sign; if (v > best) { best = v; bi = i; bj = j; } } }
  return { v: best * sign, lat: G1.lat0 + bi * G1.dlat, lon: G1.lon0 + bj * G1.dlon };
}
function updDyn() {
  const ph = argmaxBox(cur.msla, 10, 30, 120, 150, 1);   // 필리핀해 지수 영역
  dynLabel("phil", `고기압성 편차 +${ph.v.toFixed(0)} hPa`, "#ff9b7a", ph.lon, ph.lat, 0.55, layers.pres && ph.v >= 2);
  const im = cdfMax((k) => Math.hypot(cur.ivt_u[k], cur.ivt_v[k]), 24, 31.5, 116, 130);
  dynLabel("ar", `대기의 강 IVT ${im.v.toFixed(0)}`, "#3be0b0", im.lon, im.lat, 0.62, layers.moist && im.v >= 250);
  const tr = argmaxBox(cur.z500a, 40, 60, 85, 125, -1), rg = argmaxBox(cur.z500a, 25, 50, 115, 155, 1);
  const zy = (v) => 1.3 + clamp(v / 200, -1.2, 1.2) * 0.45 + 0.22;
  dynLabel("tr", `500 hPa 기압골 ${tr.v.toFixed(0)} m`, "#9cc3ff", tr.lon, tr.lat, zy(tr.v), layers.upper && tr.v <= -40);
  dynLabel("rg", `500 hPa 기압능 +${rg.v.toFixed(0)} m`, "#ff9b7a", rg.lon, rg.lat, zy(rg.v), layers.upper && rg.v >= 40);
  const jt = cdfMax((k) => Math.hypot(cur.u250[k], cur.v250[k]), 25, 45, 110, 160);
  dynLabel("jet", `250 hPa 제트 ${jt.v.toFixed(0)} m/s`, "#ffc36b", jt.lon, jt.lat, 2.0, layers.jet && jt.v >= 50);
  const ss = CASE && CASE.enso ? CASE.enso.nino34_now : null;
  dynLabel("enso", ss != null ? `엘니뇨 쪽 고수온 (11월 Niño3.4 ${ss >= 0 ? "+" : ""}${ss.toFixed(1)}°C)` : "열대 태평양 고수온", "#ffb38a", 176, 3, 0.35, layers.sst);
}
function cdfMax(fn, s, n, w, e) {
  let best = -Infinity, la = 0, lo = 0;
  for (let i = 0; i < G1.nlat; i++) { const a = G1.lat0 + i * G1.dlat; if (a < s || a > n) continue;
    for (let j = 0; j < G1.nlon; j++) { const b = G1.lon0 + j * G1.dlon; if (b < w || b > e) continue; const v = fn(i * G1.nlon + j); if (v > best) { best = v; la = a; lo = b; } } }
  return { v: best, lat: la, lon: lo };
}

/* ---------------- HUD ---------------- */
function boxAvg(arr, s, n, w, e, fn = "mean") {
  let sum = 0, c = 0, mx = -Infinity;
  for (let i = 0; i < G1.nlat; i++) { const la = G1.lat0 + i * G1.dlat; if (la < s || la > n) continue;
    for (let j = 0; j < G1.nlon; j++) { const lo = G1.lon0 + j * G1.dlon; if (lo < w || lo > e) continue; const v = arr[i * G1.nlon + j]; if (v === v) { sum += v; c++; mx = Math.max(mx, v); } } }
  return fn === "max" ? mx : sum / Math.max(c, 1);
}
const DIR16 = ["북", "북북동", "북동", "동북동", "동", "동남동", "남동", "남남동", "남", "남남서", "남서", "서남서", "서", "서북서", "북서", "북북서"];
function updHud() {
  const iu = boxAvg(cur.ivt_u, 33, 38.5, 124.5, 130), iv = boxAvg(cur.ivt_v, 33, 38.5, 124.5, 130), ivt = Math.hypot(iu, iv);
  const ta = boxAvg(cur.t850a, 33, 38.5, 124.5, 130), p = boxAvg(cur.tp6, 34, 38, 126, 129.5), pmax = boxAvg(cur.tp6, 33, 38.5, 124.5, 130, "max");
  const cape = boxAvg(cur.cape, 33, 38.5, 124.5, 130, "max"), t5 = boxAvg(cur.t500, 33, 38.5, 124.5, 130);
  const u = sampleArr(G1, cur.u850, 36.5, 127.5), v = sampleArr(G1, cur.v850, 36.5, 127.5), sp = Math.hypot(u, v);
  const dir = (Math.atan2(-u, -v) * 180 / Math.PI + 360) % 360;
  $("hI").textContent = `${ivt.toFixed(0)} kg/m/s`; $("bI").style.width = clamp(ivt / 800 * 100, 0, 100) + "%";
  $("hT").textContent = `${ta >= 0 ? "+" : "−"}${Math.abs(ta).toFixed(1)}℃`; $("bT").style.width = clamp(Math.abs(ta) / 12 * 100, 0, 100) + "%";
  $("bT").style.background = ta >= 0 ? "#ff8a6b" : "#6aaeff";
  $("hP").textContent = `${p.toFixed(1)} mm`; $("bP").style.width = clamp(p / 20 * 100, 0, 100) + "%";
  const src = D.frames.src[Math.round(clamp(tNow, 0, T - 1))];
  $("hCl").textContent = src === "IFS" ? "MUCAPE 최대" : "CAPE 최대"; $("hC").textContent = `${cape.toFixed(0)} J/kg`;
  $("h5").textContent = `${t5.toFixed(1)}℃`;
  $("hW").textContent = sp < 1 ? "약함" : `${DIR16[Math.round(dir / 22.5) % 16]} ${sp.toFixed(0)} m/s`;
  const t850 = boxAvg(cur.t850, 34, 38, 126, 129.5);
  $("hN").textContent = pmax >= 2 && cape >= 800 ? "뇌우·우박 환경" : p >= 0.4 ? (t850 < -3 ? "눈" : "비") : ivt >= 250 ? "습한 남서류" : "비 없음";
}

/* ---------------- 단계와 레이어 ---------------- */
function idxOf(utc) { const i = D.frames.times.indexOf(utc); return i < 0 ? 0 : i; }
let STEPS = [];
// 우박 뒤(12.6 12 UTC 이후) 한반도 6시간 강수가 가장 많은 시각 = 2차 강수
function secondPulse() {
  const s = CASE.series; let bi = -1;
  s.times.forEach((t, i) => { if (t >= "2026-12-06 12:00" && D.frames.times.includes(t) && (bi < 0 || s.tp6_korea[i] > s.tp6_korea[bi])) bi = i; });
  return bi < 0 ? D.frames.times[T - 1] : s.times[bi];
}
function buildSteps() {
  const c = CASE, o = c.obs, ln = c.links, e = c.enso, s = c.series;
  const iv = s.ivt.map((v, i) => [v, i]).filter(([v, i]) => s.times[i] >= o.start).sort((a, b) => b[0] - a[0])[0];
  const ivT = s.times[iv[1]], hail = (c.hail_env || []).slice().sort((a, b) => b.cape_max - a.cape_max)[0] || {};
  const reg = c.regression && c.regression.rn;
  const fen = reg ? reg.factors.find((f) => f.key === "nino34") : null;
  const sg = (v, nd = 1) => (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(nd);
  const md = (t) => (t ? `${+t.slice(5, 7)}.${+t.slice(8, 10)}` : "–");
  STEPS = [
    { id: "all", name: "전체", t: "2026-12-04 18:00", view: [132, 29, 15.5, 0.12, 0.92], L: { sst: true, pres: true, wind: true, moist: true, prec: true, conv: true, upper: false, jet: false, overlay: "none" },
      txt: `<b>${o.start.slice(5).replace("-", ".")}~${o.end.slice(5).replace("-", ".")} 전국 강수 ${o.rn_total.toFixed(0)} mm</b>(같은 날짜 평년의 ${o.rn_ratio.toFixed(0)}%, ${o.year0}년 이후 ${o.n_years}개 해 중 ${o.rn_rank}위), 기온 ${sg(o.ta_anom)}℃. 재생하면 ERA5(~${md(c.sources.era5_end)})와 IFS 분석장(${md(c.sources.ifs_start)}~)의 6시간 장으로 남서쪽 수증기 띠, 비구름, 대류 탑과 우박이 지나간다.` },
    { id: "enso", name: "① 엘니뇨·필리핀해 고기압", t: "2026-12-05 00:00", view: [140, 22, 16, 0.1, 0.8], L: { sst: true, pres: true, wind: false, moist: false, prec: false, conv: false, upper: false, jet: false, overlay: "msla" },
      txt: `열대 태평양이 뜨겁다(11월 Niño3.4 <b>${sg(e.nino34_now)}℃</b>, 1979년 이후 ${e.nino34_rank}위). 색은 해면기압 편차: 필리핀해 쪽이 높다(10일 평균 <b>${sg(ln.phil_sea_now)} hPa</b>, 같은 날짜 ${ln.n_years + 1}개 해 중 ${ln.phil_sea_rank}위). 과거 47년 동안 11월 Niño3.4와 이 지수의 상관은 r = ${sg(ln.r_nino_phil, 2)}, 엘니뇨 회귀 패턴과 이번 해면기압 편차의 공간상관 ${sg(c.patterns.msl, 2)}.` },
    { id: "ar", name: "② 남서풍·대기의 강", t: ivT, view: [126, 30, 9.5, 0.35, 0.85], L: { sst: false, pres: true, wind: true, moist: true, prec: false, conv: false, upper: false, jet: false, overlay: "t850a" },
      txt: `고기압 서쪽 가장자리를 따라 남서풍이 동중국해의 수증기를 밀어 올린다. 초록 입자는 수증기 수송(IVT) 250 이상인 '대기의 강'. 한반도 상자 IVT는 <b>${ivT.slice(5, 13).replace("-", ".")}시(UTC) ${iv[0].toFixed(0)} kg m⁻¹s⁻¹</b>로 최대, 가강수량은 평년보다 최대 <b>${sg(Math.max(...s.tcwv_z.filter((v) => v != null)))}σ</b>. 색은 850 hPa 기온 편차.` },
    { id: "upper", name: "③ 상층 기압능·제트", t: "2026-12-05 12:00", view: [124, 38, 14, 0.3, 0.8], L: { sst: false, pres: false, wind: false, moist: true, prec: false, conv: false, upper: true, jet: true, overlay: "none" },
      txt: `공중의 면은 500 hPa 고도 편차(빨강=기압능, 위로 솟음 / 파랑=기압골, 아래로 처짐). 열흘 평균으로 한반도·일본 위 기압능이 <b>${sg(c.upper.ridge.anom, 0)} m</b>(${sg(c.upper.ridge.sigma)}σ, ${c.upper.ridge.n}개 해 중 ${c.upper.ridge.rank}위), 몽골·바이칼 쪽은 ${sg(c.upper.trough.anom, 0)} m. 둘 사이로 남서 기류가 계속 들어와 따뜻하고 습한 공기를 날랐다. 주황 입자는 250 hPa 제트(45 m/s 이상).` },
    { id: "hail", name: "④ 우박 뇌우 12.5~6", t: "2026-12-05 12:00", view: [126.7, 34.2, 5.2, 0.25, 0.92], L: { sst: true, pres: false, wind: true, moist: true, prec: true, conv: true, upper: false, jet: false, overlay: "none" },
      txt: `흰 탑은 대류 에너지(${hail.src === "IFS" ? "MUCAPE" : "CAPE"}) 500 J/kg 이상이면서 6시간 강수 1 mm 이상인 곳, 얼음 알갱이는 800 J/kg·2 mm 이상인 곳이다. ${hail.name || ""} ${hail.time ? hail.time.slice(5, 13).replace("-", ".") + "시(UTC)" : ""}: MUCAPE 최대 <b>${(hail.cape_max || 0).toFixed(0)} J/kg</b>, 500 hPa ${(hail.t500 || 0).toFixed(1)}℃(${sg(hail.t500_z || 0)}σ), 0℃ 고도 ${(hail.frz || 0).toFixed(0)} m, 가강수량 ${(hail.tcwv || 0).toFixed(0)} mm. 따뜻한 바다(SST 편차 색) 위 고온다습한 하층이 불안정을 키웠다. 고리는 보도된 우박 지점.` },
    { id: "rain", name: "⑤ 강수 결과", t: secondPulse(), view: [128, 34, 8.5, 0.1, 0.9], L: { sst: false, pres: true, wind: false, moist: true, prec: true, conv: true, upper: false, jet: false, overlay: "tp6" },
      txt: `색은 6시간 강수량. ${o.start.slice(5).replace("-", ".")}~${o.end.slice(5).replace("-", ".")} 1 mm 이상 비가 온 날 <b>${o.wet_days}일/${o.n_days}일</b>. 11월 인자 회귀에서 엔소 기여 ${fen ? `<b>${sg(fen.contribution)} mm</b>(5~95% ${sg(fen.lo)}~${sg(fen.hi)})` : "–"}, 교차검증 R² ${reg ? reg.r2_cv.toFixed(2) : "–"}: 10일 강수는 우연 변동이 커서 기여도는 범위로 읽는다.` },
  ];
  const box = $("steps"); box.innerHTML = "";
  STEPS.forEach((s, i) => { const b = document.createElement("button"); b.className = "chip step" + (i === 0 ? " on" : ""); b.textContent = s.name; b.onclick = () => goStep(i); box.appendChild(b); });
}
let stepI = 0;
function goStep(i) {
  stepI = i; const s = STEPS[i];
  document.querySelectorAll(".step").forEach((b, k) => b.classList.toggle("on", k === i));
  Object.assign(layers, s.L); syncLayerChips();
  tNow = idxOf(s.t); $("time").value = tNow; setPlaying(i === 0);
  setView(s.view[0], s.view[1], s.view[2] * (portrait() ? 1.35 : 1), s.view[3], s.view[4]);
  $("txt").innerHTML = s.txt; refresh(true); legend(); viewOffset();
}
const LAYERS = [["prec", "비·눈·구름", "#8fd0ff"], ["conv", "대류·우박", "#f4fbff"], ["wind", "850 hPa 바람", "#b9f"], ["moist", "수증기 수송", "#3be0b0"],
  ["pres", "등압선", "#ff9b7a"], ["sst", "해수면온도 편차", "#ffb38a"], ["upper", "500 hPa 편차", "#9cc3ff"], ["jet", "제트", "#ffc36b"]];
const OVER = [["none", "색 없음"], ["t850a", "850 hPa 기온 편차"], ["msla", "해면기압 편차"], ["tp6", "6시간 강수"]];
function buildLayerChips() {
  const box = $("layers"); box.innerHTML = "";
  for (const [k, n, c] of LAYERS) { const b = document.createElement("button"); b.className = "chip lay"; b.dataset.k = k; b.textContent = n; b.dataset.c = c;
    b.onclick = () => { layers[k] = !layers[k]; syncLayerChips(); refresh(true); }; box.appendChild(b); }
  for (const [k, n] of OVER) { const b = document.createElement("button"); b.className = "chip ov"; b.dataset.k = k; b.textContent = n;
    b.onclick = () => { layers.overlay = k; syncLayerChips(); refresh(true); legend(); }; box.appendChild(b); }
}
function syncLayerChips() {
  document.querySelectorAll(".lay").forEach((b) => { const on = layers[b.dataset.k]; b.classList.toggle("on", on); b.style.background = on ? b.dataset.c : ""; });
  document.querySelectorAll(".ov").forEach((b) => { const on = layers.overlay === b.dataset.k; b.classList.toggle("on", on); b.style.background = on ? "#e8eef7" : ""; });
  oceanMat && (oceanMat.uniforms.sstOn.value = layers.sst ? 1 : 0);
}
function legend() {
  const el = $("legend"), m = layers.overlay; el.innerHTML = "";
  if (m === "none") { if (layers.sst) el.innerHTML = `<span>바다 색: 해수면온도 편차(ERA5 ${CASE.sources.era5_end.slice(5, 10).replace("-", ".")}, 평년 1991~2020) 파랑 −  빨강 +</span>`; return; }
  const c = document.createElement("canvas"); c.width = 150; c.height = 9; const x = c.getContext("2d");
  for (let i = 0; i < 150; i++) { const t = i / 149 * 2 - 1; let col;
    if (m === "tp6") { const p = i / 149; col = p < 0.5 ? `rgb(${115 - 77 * p * 2},${217 - 128 * p * 2},${140 + 102 * p * 2})` : `rgb(${38 + 153 * (p - 0.5) * 2},${89 - 38 * (p - 0.5) * 2},${242 - 25 * (p - 0.5) * 2})`; }
    else col = t > 0 ? `rgb(255,${255 - 214 * t},${255 - 224 * t})` : `rgb(${255 + 224 * t},${255 + 163 * t},255)`;
    x.fillStyle = col; x.fillRect(i, 0, 1, 9); }
  const lab = { t850a: ["−10", "+10 ℃ (평년 대비)"], msla: ["−12", "+12 hPa (평년 대비)"], tp6: ["0", "30 mm/6시간"] }[m];
  el.append(Object.assign(document.createElement("span"), { textContent: lab[0] }), c, Object.assign(document.createElement("span"), { textContent: lab[1] }));
}

/* ---------------- 시간 조작 ---------------- */
function setPlaying(p) { playing = p; $("play").textContent = p ? "❚❚" : "▶"; $("play").setAttribute("aria-label", p ? "정지" : "재생"); }
function fmtKST(utc) {
  const d = new Date(utc.replace(" ", "T") + ":00Z"); d.setUTCHours(d.getUTCHours() + 9);
  return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 ${String(d.getUTCHours()).padStart(2, "0")}시 KST`;
}
function updWhen() {
  const i = Math.round(clamp(tNow, 0, T - 1));
  $("when").textContent = fmtKST(D.frames.times[i]);
  const src = D.frames.src[i]; $("src").textContent = src === "IFS" ? "IFS 분석장" : "ERA5"; $("src").className = "badge" + (src === "IFS" ? " ifs" : "");
}
function buildEvents() {
  const ev = [["12.5 21시 호남 우박", "2026-12-05 12:00"], ["12.6 13시 제주 우박", "2026-12-06 06:00"], ["IVT 최대", null], ["2차 강수", secondPulse()]];
  const s = CASE.series, o = CASE.obs;
  const iv = s.ivt.map((v, i) => [v, i]).filter(([v, i]) => s.times[i] >= o.start).sort((a, b) => b[0] - a[0])[0];
  const short = (t) => fmtKST(t).replace(" KST", "").replace("월 ", ".").replace("일 ", " ");
  ev[2][1] = s.times[iv[1]]; ev[2][0] = `IVT 최대 ${short(ev[2][1])}`; ev[3][0] = `2차 강수 ${short(ev[3][1])}`;
  const box = $("events"); box.innerHTML = "";
  for (const [n, t] of ev) { if (D.frames.times.indexOf(t) < 0) continue; const b = document.createElement("button"); b.textContent = n; b.onclick = () => { tNow = idxOf(t); $("time").value = tNow; setPlaying(false); refresh(true); }; box.appendChild(b); }
}

/* ---------------- 시작 ---------------- */
const portrait = () => innerWidth < innerHeight;
async function init() {
  D = await loadAll(); CASE = D.case;
  const fr = D.frames; T = fr.times.length;
  for (const k of KEYS) if (fr[k]) F[k] = decode(fr[k], k === "tp6" || k === "cape");
  G1 = { lat0: F.msl.lat0, dlat: F.msl.dlat, nlat: F.msl.nlat, lon0: F.msl.lon0, dlon: F.msl.dlon, nlon: F.msl.nlon };
  const ssta = decode(fr.ssta), orog = decode(fr.orog, true);
  const mask = await loadMask(D.mask);
  const tg = buildTerrain(mask, orog);
  buildOcean(ssta); buildOverlay(tg); buildIso(); buildPrecip(); staticLabels(); buildHailMarks();
  PW = makeTrails(2200, [0.75, 0.65, 1], 0.85); PM = makeTrails(1600, [0.2, 0.9, 0.7], 0.95); PJ = makeTrails(900, [1, 0.75, 0.35], 0.9);
  const ti = $("time"); ti.max = T - 1;
  ti.oninput = () => { tNow = +ti.value; setPlaying(false); refresh(); };
  $("play").onclick = () => setPlaying(!playing);
  $("spd").oninput = (e) => (speed = +e.target.value);
  buildSteps(); buildLayerChips(); buildEvents();
  setView(129, 31, 13.5 * (portrait() ? 1.35 : 1), 0.15, 0.95, true);
  goStep(0);
  $("load").style.opacity = 0; setTimeout(() => $("load").remove(), 700);
  setTimeout(() => { if (!hintShown) { $("hint").style.opacity = 1; hintShown = true; setTimeout(hideHint, 3500); } }, 900);
  let full = false;
  $("viewBtn").onclick = () => { full = !full; $("top").style.display = $("bottom").style.display = full ? "none" : ""; $("viewBtn").textContent = full ? "☰ 메뉴 보기" : "⛶ 그림만";
    if (full) setView(140, 25, 17 * (portrait() ? 1.4 : 1), 0, 0.85); placeViewBtn(); };
  placeViewBtn(); addEventListener("resize", placeViewBtn);
  let last = performance.now();
  (function loop(now) {
    const dt = Math.min(0.05, (now - last) / 1000); last = now; clock += dt;
    if (playing) { tNow += dt * speed * 0.9; if (tNow > T - 1) tNow = 0; $("time").value = tNow; }
    refresh(); updWhen();
    const tms = new Date(D.frames.times[Math.floor(clamp(tNow, 0, T - 1))].replace(" ", "T") + ":00Z").getTime() + (tNow % 1) * 6 * 3.6e6;
    updHailMarks(tms);
    PW.mesh.visible = layers.wind; PM.mesh.visible = layers.moist; PJ.mesh.visible = layers.jet;
    if (layers.wind) stepTrails(PW, "u850", "v850", 0.06, (lo, la) => Math.max(terrainY(lo, la), 0) + 0.3, (s) => [0.55 + s * 0.02, 0.6 + s * 0.01, 1], anywhere, dt);
    if (layers.moist) stepTrails(PM, "ivt_u", "ivt_v", 0.0028, (lo, la) => Math.max(terrainY(lo, la), 0) + 0.18,
      (s) => [0.1, 0.55 + Math.min(s / 900, 0.45), 0.45 + Math.min(s / 1500, 0.3)],
      { ok: (lo, la, u, v) => Math.hypot(u, v) >= 150, pick: () => pickCDF(ivtCDF) }, dt);
    if (layers.jet) stepTrails(PJ, "u250", "v250", 0.02, () => 1.9, (s) => [1, 0.5 + Math.min((s - 40) / 60, 0.45), 0.2],
      { ok: (lo, la, u, v) => Math.hypot(u, v) >= 40, pick: () => pickCDF(jetCDF) }, dt);
    stepPrecip(dt);
    oceanMat.uniforms.t.value = clock; cloudMat.uniforms.t.value = clock;
    updCam(); renderer.render(scene, camera);
    requestAnimationFrame(loop);
  })(last);
}
function viewOffset() {
  const w = innerWidth, h = innerHeight, top = $("top").style.display === "none" ? 0 : $("top").getBoundingClientRect().bottom;
  const bot = $("bottom").style.display === "none" ? 0 : h - $("bottom").getBoundingClientRect().top;
  camera.setViewOffset(w, h, 0, Math.round((bot - top) / 2), w, h);
}
function placeViewBtn() { viewOffset(); const r = $("top").getBoundingClientRect(); $("viewBtn").style.top = (r.bottom + 8) + "px"; }
init().catch((e) => { console.error(e); $("load").textContent = "자료를 불러오지 못했습니다: " + e.message; });
})();
