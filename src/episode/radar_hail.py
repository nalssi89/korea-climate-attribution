"""기상청 이중편파 레이더 우박 탐지 산출물(실황감시 화면)로 제주 우박 띠와 면적을 추정한다.

    python -m src.episode.radar_hail

입력: data/episode/radar/jeju_YYYYmmddHHMM.png (KST, 10분 간격, 2.5차원 '우박 가능영역(지상)' 3개창 화면)
      사용자가 제공한 화면 갈무리이며 git에 넣지 않는다.
방법
1. 지도 맞춤: 화면의 관측 지점 점(빨강·파랑) 13곳의 화소 위치와 지점 위경도로 람베르트 정각원추도법
   (기상청 레이더 합성장과 같은 표준위선 30·60°N, 원점 38°N 126°E) 좌표에 대한 아핀 변환을 최소제곱으로 맞춘다.
   화면마다 몇 화소씩 어긋나 있어 같은 점들의 이동량(중앙값)으로 정렬한다.
2. 범주 화소: 지상우박(검정), 우박위험(보라), 우박가능(주황). 검정은 해안선·글자와 겹치므로 3×3 열림 연산으로
   가는 선을 지우고 채워진 영역만 남긴다(1~2화소짜리 아주 작은 지상우박은 빠질 수 있다).
3. 제주 육지: 화면의 해안선(관측 지점 점 포함)을 경계로 바다 쪽을 채워 남은 본섬. 실제 면적(1,833 km²)과 비교해 점검한다.
4. 우박 띠: 셀이 10분에 약 15 km씩 움직여 10분 화면만 합치면 사이가 빈다. 이웃 화면 사이를 앞 화면 모양의
   평행 이동(앞 절반)과 뒤 화면 모양의 역이동(뒤 절반)으로 메운다. 화면만 합친 면적을 하한으로 함께 낸다.
5. 검증: 보도된 우박 지점과 띠의 거리, 셀 이동과 분석장(850·250 hPa 평균) 바람 비교.
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
from pyproj import Geod, Proj
from scipy import ndimage

from .. import config as C
from ..common import get_logger

log = get_logger("episode.radar_hail")
DIR = C.DATA / "episode" / "radar"
PROJ = Proj(proj="lcc", lat_1=30, lat_2=60, lat_0=38, lon_0=126, ellps="WGS84")
H, W = 800, 740                     # 주 패널(왼쪽 큰 지도)만 쓴다
# 기준 화면(12:50)에서 읽은 관측 지점 점의 화소 중심 ↔ 지점 위경도
CTRL = {
    "고산": ((261.9, 451.6), (33.2938, 126.1628)), "마라도": ((285.5, 496.5), (33.1206, 126.2672)),
    "서귀포": ((350.0, 464.0), (33.2462, 126.5653)), "성산": ((418.8, 426.5), (33.3868, 126.8802)),
    "성판악": ((361.5, 427.5), (33.3850, 126.6200)), "추자도": ((291.5, 278.5), (33.9620, 126.3003)),
    "여서도": ((425.9, 270.4), (33.9880, 126.9230)), "거문도": ((509.6, 258.1), (34.0284, 127.3089)),
    "가거도": ((30.5, 247.5), (34.0730, 125.1290)), "흑산도": ((108.5, 88.5), (34.6872, 125.4510)),
    "홍도": ((52.5, 87.8), (34.6830, 125.2040)), "소리도": ((614.5, 150.5), (34.4160, 127.7980)),
    "서거차도": ((208.5, 202.5), (34.2510, 125.9150)),
}
COLORS = {"ground": (0, 0, 0), "risk": (128, 0, 128), "possible": (255, 69, 0)}
LABEL = {"ground": "지상우박", "risk": "우박위험 이상", "possible": "우박가능 이상"}
JEJU_BOX = (33.08, 33.62, 126.10, 127.00)          # 남, 북, 서, 동
JEJU_AREA = 1833.2                                  # 제주 본섬 면적(km², 참고값)
FIELD_M2 = 105 * 68                                 # 국제 규격 축구장(FIFA 권장 105 m × 68 m) = 7,140 m². 언론 환산과 같은 기준
WORLDCOVER = C.DATA / "episode" / "landcover" / "wc.tif"   # ESA WorldCover 10 m 2021 v200, N33E126 타일(익명 공개)
WC_URL = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N33E126_Map.tif"
WC_CLASS = {10: "산림(나무)", 20: "관목", 30: "초지", 40: "농경지", 50: "시가지", 60: "나지", 80: "물", 90: "습지", 95: "맹그로브", 100: "이끼"}
# 언론 보도(제주도 잠정 집계, 12.7~12): 농작물 피해 5,740 ha = 월동무 3,000 + 노지감귤 1,650 + 하우스감귤 800(비닐 파손)
MEDIA_DAMAGE_HA = 5740


class Georef:
    def __init__(self):
        px = np.array([v[0] for v in CTRL.values()])
        ll = np.array([v[1] for v in CTRL.values()])
        X, Y = PROJ(ll[:, 1], ll[:, 0])
        A = np.c_[X, Y, np.ones_like(X)]
        self.cx = np.linalg.lstsq(A, px[:, 0], rcond=None)[0]
        self.cy = np.linalg.lstsq(A, px[:, 1], rcond=None)[0]
        r = np.c_[A @ self.cx - px[:, 0], A @ self.cy - px[:, 1]]
        self.km_px = (1 / np.hypot(*self.cx[:2]) / 1000 + 1 / np.hypot(*self.cy[:2]) / 1000) / 2
        self.km2 = (1 / np.hypot(*self.cx[:2]) / 1000) * (1 / np.hypot(*self.cy[:2]) / 1000)
        self.rmse_km = float(np.sqrt((r ** 2).sum(1).mean()) * self.km_px)
        self.Minv = np.linalg.inv(np.array([self.cx[:2], self.cy[:2]]))

    def ll2px(self, lat, lon):
        X, Y = PROJ(lon, lat)
        return self.cx[0] * X + self.cx[1] * Y + self.cx[2], self.cy[0] * X + self.cy[1] * Y + self.cy[2]

    def px2ll(self, x, y):
        XY = self.Minv @ np.vstack([np.ravel(x) - self.cx[2], np.ravel(y) - self.cy[2]])
        lon, lat = PROJ(XY[0], XY[1], inverse=True)
        return lat, lon


def _rgb(path):
    from PIL import Image
    return np.array(Image.open(path).convert("RGB")).astype(int)


def _dots(a):
    red = (a[..., 0] > 230) & (a[..., 1] < 30) & (a[..., 2] < 30)
    blue = (a[..., 0] < 30) & (a[..., 1] < 30) & (a[..., 2] > 230)
    out = []
    for m in (red[:, :725], blue[:, :725]):
        lab, n = ndimage.label(m)
        for (y, x), s in zip(ndimage.center_of_mass(m, lab, range(1, n + 1)), ndimage.sum(m, lab, range(1, n + 1))):
            if 6 <= s <= 80:
                out.append((x, y))
    return np.array(out), red, blue


def _offset(a):
    """기준 화면 대비 이 화면의 화소 이동량(지점 점들의 중앙값)."""
    d, _, _ = _dots(a)
    sh = []
    for r in (v[0] for v in CTRL.values()):
        k = np.argmin(np.hypot(*(d - r).T))
        if np.hypot(*(d[k] - np.array(r))) < 10:
            sh.append(d[k] - np.array(r))
    return np.median(np.array(sh), 0), len(sh)


def _aligned(path):
    A = _rgb(path)
    o, n = _offset(A)
    a = np.stack([ndimage.shift(A[..., i], (-o[1], -o[0]), order=0, mode="nearest") for i in range(3)], -1)[:H, :W]
    return a, o, n


def island_mask(a, g: Georef, box_m):
    """해안선(검정)과 관측 지점 점을 경계로 바다를 채우고 남은 제주 본섬."""
    _, red, blue = _dots(a)
    bar = (a.sum(2) < 40) | red[:H, :W] | blue[:H, :W]
    bar = ndimage.binary_dilation(bar, iterations=2)                 # 경계 틈을 메운다
    sea = ndimage.label(~bar & box_m)[0]
    sx, sy = g.ll2px(33.15, 126.15)
    sea_m = ndimage.binary_dilation(sea == sea[int(sy), int(sx)], iterations=2)
    isl = box_m & ~sea_m
    lab, n = ndimage.label(isl)
    return lab == 1 + int(np.argmax(ndimage.sum(isl, lab, range(1, n + 1))))


def _cells(m, near):
    lab, n = ndimage.label(m)
    keep = np.zeros_like(m)
    for i in range(1, n + 1):
        c = lab == i
        if (c & near).any():
            keep |= c
    return keep


def _sweep(cells: dict, steps: int = 30):
    out = np.zeros_like(next(iter(cells.values())))
    cen = {t: np.array(ndimage.center_of_mass(c)) for t, c in cells.items() if c.any()}
    ts = sorted(cen)
    for a, b in zip(ts[:-1], ts[1:]):
        d = cen[b] - cen[a]
        for fr in np.linspace(0, 1, steps):
            src, sh = (cells[a], fr * d) if fr <= 0.5 else (cells[b], -(1 - fr) * d)
            out |= ndimage.shift(src.astype(float), sh, order=0) > 0.5
    for t in ts:
        out |= cells[t]
    return out, cen


def _polys(mask, g: Georef, min_px: int = 12, step: int = 2):
    """마스크 윤곽을 위경도 다각형 목록으로 (지도 그리기용, 점을 솎는다)."""
    import contourpy
    gen = contourpy.contour_generator(z=mask.astype(float))
    out = []
    for line in gen.lines(0.5):
        if len(line) < min_px:
            continue
        line = line[::step]
        la, lo = g.px2ll(line[:, 0], line[:, 1])
        out.append([[round(float(x), 4), round(float(y), 4)] for x, y in zip(lo, la)])
    return out


def run() -> dict:
    files = sorted(DIR.glob("jeju_*.png"))
    if not files:
        raise FileNotFoundError(f"{DIR}에 jeju_YYYYmmddHHMM.png 화면이 없다")
    g = Georef()
    log.info("지도 맞춤: 지점 %d곳, 잔차 RMSE %.2f km, 화소 %.3f km", len(CTRL), g.rmse_km, g.km_px)
    yy, xx = np.mgrid[0:H, 0:W]
    la, lo = (v.reshape(H, W) for v in g.px2ll(xx, yy))
    s, n, w, e = JEJU_BOX
    box_m = (la > s) & (la < n) & (lo > w) & (lo < e)
    times, imgs = [], {}
    for f in files:
        t = dt.datetime.strptime(f.stem.split("_")[1], "%Y%m%d%H%M")
        a, o, nm = _aligned(f)
        times.append(t)
        imgs[t] = a
        log.info("%s 화면 이동 %s (점 %d개)", t, np.round(o, 1).tolist(), nm)
    # 해안에 붙은 우박 덩어리는 바다 채우기를 막아 그 바다를 육지로 잘못 넣는다. 덩어리는 화면마다 자리가 바뀌므로
    # 모든 화면에서 육지인 곳(교집합)만 육지로 본다. 해안선 틈으로 바다가 새어 섬이 크게 줄어든 화면은 뺀다.
    masks = [m for m in (island_mask(imgs[t], g, box_m) for t in times) if m.sum() * g.km2 > 0.8 * JEJU_AREA]
    isl = np.logical_and.reduce(masks)
    log.info("제주 육지: 화면 %d장 교집합, %.1f km² (참고 %.1f km²)", len(masks), isl.sum() * g.km2, JEJU_AREA)
    near = ndimage.binary_dilation(isl, iterations=15)          # 섬에서 약 6 km 안에 닿는 셀만 제주 셀로 본다
    raw = {t: {k: (np.abs(imgs[t] - np.array(c)).sum(2) < 10) for k, c in COLORS.items()} for t in times}
    for t in times:
        raw[t]["ground"] = ndimage.binary_opening(raw[t]["ground"], structure=np.ones((3, 3)))
    lv = {"ground": ("ground",), "risk": ("ground", "risk"), "possible": ("ground", "risk", "possible")}
    km2 = g.km2
    res = dict(source="기상청 이중편파 레이더 우박 탐지 산출물(실황감시 화면 갈무리, 2.5차원 '우박 가능영역(지상)', 10분 간격)",
               georef=dict(n_points=len(CTRL), rmse_km=round(g.rmse_km, 2), km_per_px=round(g.km_px, 3),
                           projection="LCC 30·60°N, 원점 38°N 126°E"),
               island_area_km2=round(float(isl.sum() * km2), 1), island_area_ref_km2=JEJU_AREA,
               times=[t.strftime("%Y-%m-%d %H:%M") for t in times], levels={}, polys={})
    masks = {}
    for k, comb in lv.items():
        cells = {t: _cells(np.logical_or.reduce([raw[t][c] for c in comb]), near) for t in times}
        snap = np.logical_or.reduce(list(cells.values()))
        sw, cen = _sweep(cells)
        masks[k] = sw & isl
        if k == "ground":
            masks["ground_snapshot"] = snap & isl
        res["levels"][k] = dict(label=LABEL[k], per_frame_land=[round(float((cells[t] & isl).sum() * km2), 1) for t in times],
                                snapshot_land=round(float((snap & isl).sum() * km2), 1),
                                swath_land=round(float((sw & isl).sum() * km2), 1), swath_total=round(float(sw.sum() * km2), 1))
        res["polys"][k] = _polys(sw, g)
        if k == "ground":
            res["polys"]["ground_frames"] = {t.strftime("%H:%M"): _polys(cells[t], g, min_px=6, step=1) for t in times}
            geod, trk = Geod(ellps="WGS84"), []
            for t in sorted(cen):
                y, x = cen[t]
                trk.append(dict(kst=t.strftime("%Y-%m-%d %H:%M"), lat=round(float(la[int(y), int(x)]), 3),
                                lon=round(float(lo[int(y), int(x)]), 3)))
            for p, q in zip(trk[:-1], trk[1:]):
                az, _, dist = geod.inv(p["lon"], p["lat"], q["lon"], q["lat"])
                mins = (dt.datetime.fromisoformat(q["kst"]) - dt.datetime.fromisoformat(p["kst"])).seconds / 60
                q["speed_kmh"], q["heading"] = round(dist / 1000 * 60 / mins), round(az % 360)
            res["track"] = trk
            dist_g = ndimage.distance_transform_edt(~sw) * g.km_px
            res["swath_len_km"] = round(float(sum(geod.inv(p["lon"], p["lat"], q["lon"], q["lat"])[2] for p, q in zip(trk[:-1], trk[1:])) / 1000), 1)
        if k == "possible":
            dist_p = ndimage.distance_transform_edt(~sw) * g.km_px
    res["polys"]["island"] = _polys(isl, g, step=3)
    # 보도된 우박 지점과의 거리
    from .export import HAIL_REPORTS
    chk = []
    for nm, rla, rlo, kt, cm in HAIL_REPORTS:
        if rla > 34:
            continue
        x, y = g.ll2px(rla, rlo)
        chk.append(dict(name=nm, kst=kt, cm=cm, d_ground=round(float(dist_g[int(round(y)), int(round(x))]), 1),
                        d_possible=round(float(dist_p[int(round(y)), int(round(x))]), 1)))
    res["reports"] = chk
    res["steering"] = steering(res["track"])
    gl = res["levels"]["ground"]
    res["estimate"] = dict(central=gl["swath_land"], low=gl["snapshot_land"], high=res["levels"]["risk"]["swath_land"],
                           possible=res["levels"]["possible"]["swath_land"],
                           frac_island=round(100 * gl["swath_land"] / JEJU_AREA, 1),
                           width_km=round(gl["swath_total"] / max(res["swath_len_km"], 1), 1))
    res["landcover"] = landcover(masks, isl, g)
    e = res["estimate"]
    res["fields"] = dict(field_m2=FIELD_M2, **{k: int(round(e[k] * 1e6 / FIELD_M2, -2)) for k in ("central", "low", "high", "possible")},   # 백 개 단위
                         media_ha=MEDIA_DAMAGE_HA, media=int(round(MEDIA_DAMAGE_HA * 1e4 / FIELD_M2, -1)))
    res["sentences"] = sentences(res)
    for p in (C.OUT / "case_2026-12_radar_hail.json", C.ROOT / "site" / "data" / "case" / "radar_hail.json"):
        p.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")))
    log.info("제주 지상우박 띠 육지 %.1f km² (하한 %.1f, 상한 %.1f), 우박가능 띠 %.1f km²",
             gl["swath_land"], gl["snapshot_land"], res["estimate"]["high"], res["estimate"]["possible"])
    return res


def landcover(masks: dict, isl, g: Georef, step: int = 3) -> dict | None:
    """띠 안의 토지 피복 구성(ESA WorldCover 10 m, 30 m 간격 표본). 언론의 '농지 피해 면적'과 견주려고 쓴다."""
    if not WORLDCOVER.exists():
        log.warning("WorldCover 타일이 없어 토지 피복을 건너뛴다: %s 를 %s 로 받는다", WC_URL, WORLDCOVER)
        return None
    import rasterio
    from rasterio.windows import from_bounds
    s, n, w, e = JEJU_BOX
    with rasterio.open(WORLDCOVER) as src:
        win = from_bounds(w, s, e, n, src.transform)
        lc = src.read(1, window=win)[::step, ::step]
        tr = src.window_transform(win)
    rows, cols = np.mgrid[0:lc.shape[0], 0:lc.shape[1]] * step
    lon = tr.c + (cols + 0.5) * tr.a
    lat = tr.f + (rows + 0.5) * tr.e
    x, y = g.ll2px(lat.ravel(), lon.ravel())
    xi, yi = np.round(x).astype(int), np.round(y).astype(int)
    ok = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
    cls = lc.ravel()[ok]
    xi, yi = xi[ok], yi[ok]
    out = {}
    for k, m in {"island": isl, **masks}.items():
        inside = m[yi, xi]
        tot = inside.sum()
        area = float(m.sum() * g.km2)
        frac = {WC_CLASS.get(int(c), str(c)): round(float((cls[inside] == c).sum() / tot * 100), 1) for c in np.unique(cls[inside])}
        out[k] = dict(area_km2=round(area, 1), pct=dict(sorted(frac.items(), key=lambda kv: -kv[1])),
                      crop_ha=round(area * 100 * frac.get("농경지", 0) / 100))
    return out


def steering(track: list) -> dict | None:
    """셀 이동과 분석장 850·250 hPa 평균 바람(대류 셀 이동의 근사) 비교. 셀 시각을 6시간 분석 사이에서 선형 보간한다."""
    try:
        from . import analyze as A
        t0 = dt.datetime.fromisoformat(track[0]["kst"]) - dt.timedelta(hours=9)
        ds = A.load_fields(t0.replace(hour=t0.hour // 6 * 6, minute=0), t0.replace(hour=t0.hour // 6 * 6, minute=0) + dt.timedelta(hours=6))
    except Exception as e:      # 사례 자료가 없으면 비교를 건너뛴다
        log.warning("분석장 바람 비교 건너뜀: %s", type(e).__name__)
        return None
    lat = np.mean([p["lat"] for p in track]); lon = np.mean([p["lon"] for p in track])
    sub = ds.sel(lat=slice(lat + 0.25, lat - 0.25), lon=slice(lon - 0.5, lon + 0.5)).mean(["lat", "lon"])
    tm = dt.datetime.fromisoformat(track[len(track) // 2]["kst"]) - dt.timedelta(hours=9)
    w = (tm - dt.datetime.fromisoformat(str(sub.time.values[0])[:19])).total_seconds() / 21600
    u = (1 - w) * float((sub.u850[0] + sub.u250[0]) / 2) + w * float((sub.u850[1] + sub.u250[1]) / 2)
    v = (1 - w) * float((sub.v850[0] + sub.v250[0]) / 2) + w * float((sub.v850[1] + sub.v250[1]) / 2)
    sp = [p["speed_kmh"] for p in track if "speed_kmh" in p]
    hd = [p["heading"] for p in track if "heading" in p]
    return dict(src=str(ds.src.values[0]), wind_kmh=round(float(np.hypot(u, v) * 3.6)), wind_to=round(float(np.degrees(np.arctan2(u, v)) % 360)),
                cell_kmh=round(float(np.mean(sp))), cell_to=round(float(np.mean(hd))))


def sentences(r: dict) -> list:
    e, tr, st = r["estimate"], r["track"], r["steering"]
    inside = sum(x["d_ground"] == 0 for x in r["reports"])
    near = sum(x["d_ground"] <= 3 for x in r["reports"])
    out = [f"레이더 지상우박 셀은 {tr[0]['kst'][11:]}~{tr[-1]['kst'][11:]} KST 고산 앞바다에서 성산·우도 동쪽까지 "
           f"평균 시속 {st['cell_kmh'] if st else '-'} km로 동북동({st['cell_to'] if st else '-'}°)으로 움직이며 섬 남부를 가로질렀다(이동 거리 {r['swath_len_km']} km).",
           f"10분 화면 사이를 이동 보간한 지상우박 띠는 제주 육지 약 {e['central']:.0f} km²(본섬의 {e['frac_island']:.0f}%, 평균 폭 약 {e['width_km']:.0f} km)다. "
           f"화면 6장만 합치면 {e['low']:.0f} km²(하한), 우박위험까지 넣으면 {e['high']:.0f} km², 넓은 '우박가능' 띠는 {e['possible']:.0f} km²다.",
           f"보도된 제주 우박 지점 {len(r['reports'])}곳 중 {inside}곳이 지상우박 띠 안, {near}곳이 3 km 안에 있다(지도 맞춤 오차 약 {r['georef']['rmse_km']} km)."]
    if st:
        ratio = st["cell_kmh"] / max(st["wind_kmh"], 1)
        out.append(f"셀 이동 방향({st['cell_to']}°)은 {st['src']} 분석장의 850·250 hPa 평균 바람({st['wind_to']}°)과 거의 같고, 속도는 셀이 "
                   f"{ratio:.1f}배 빠르다(셀 시속 {st['cell_kmh']} km, 평균 바람 시속 {st['wind_kmh']} km). 강한 서남서 상층 기류가 뇌우를 빠르게 "
                   "끌고 갔다는 뜻이며, 두 층 평균은 이동 속도의 대략적인 지표일 뿐이다.")
    fd = r.get("fields")
    if fd:
        out.append(f"국제 규격 축구장(105×68 m = {fd['field_m2']:,} m²)으로 환산하면 지상우박 띠는 약 {fd['central']:,}개"
                   f"(범위 {fd['low']:,}~{fd['high']:,}개), 우박가능 띠는 약 {fd['possible']:,}개 넓이다. "
                   f"언론의 '축구장 {fd['media']:,}개'는 제주도 잠정 농작물 피해 {fd['media_ha']:,} ha(월동무·노지감귤·하우스감귤)를 같은 기준으로 바꾼 값으로, "
                   f"띠 면적의 {100 * fd['media_ha'] / (e['central'] * 100):.0f}%다.")
    lc = r.get("landcover")
    if lc:
        g = lc["ground"]
        out.append(f"ESA WorldCover(10 m)로 보면 띠 안은 나무 {g['pct'].get('산림(나무)', 0):.0f}%(한라산 남사면 숲과 과수원), 농경지 {g['pct'].get('농경지', 0):.0f}%, "
                   f"초지 {g['pct'].get('초지', 0):.0f}%, 시가지 {g['pct'].get('시가지', 0):.0f}%다. 띠 안 농경지는 약 {g['crop_ha']:,} ha"
                   f"(하한 {lc['ground_snapshot']['crop_ha']:,}, 상한 {lc['risk']['crop_ha']:,} ha)로 잠정 피해 면적과 규모가 같다. "
                   "다만 감귤원은 위성 피복에서 '나무'로 분류될 수 있어 두 값이 같은 땅을 가리킨다고 볼 수는 없다.")
    out.append("띠 면적은 우박이 떨어졌을 가능성이 높은 땅의 넓이이며, 실제 피해는 우박 크기, 지속 시간, 작물 종류에 따라 달라진다. 피해 신고는 12월 16일까지 받아 잠정치는 바뀔 수 있다.")
    return out


if __name__ == "__main__":
    run()
