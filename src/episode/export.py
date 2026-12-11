"""사례 분석 결과 내보내기: 문장(규칙 기반), 사이트 자료(site/data/case/), 그림(reports/figures/), 보고서(reports/)."""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd
import xarray as xr

from .. import config as C
from .. import narrative as N
from ..common import get_logger
from ..export import _dump, grid
from . import LAT, LON

log = get_logger("episode.export")
SITE = C.ROOT / "site" / "data" / "case"
KST = pd.Timedelta(hours=9)
AR_IVT = 250.0          # 대기의 강 기준 (Ralph et al. 2019, BAMS: IVT ≥ 250 kg m⁻¹ s⁻¹)

# 우박 보고: 사용자가 공개 보도·제보로 정리한 우박 피해지도(2026-12-10 기준)의 지점·시각·크기(근사). 기상 관측값이 아니다.
HAIL_REPORTS = [
    ("함평 대동면", 35.123, 126.555, "2026-12-05 21:00", 2.6), ("함평읍 석성리", 35.064, 126.516, "2026-12-05 21:00", 2.6),
    ("함평 나산면", 35.180, 126.600, "2026-12-05 21:00", 1.5), ("무안 현경면", 35.030, 126.345, "2026-12-05 21:00", 1.5),
    ("광주 광산구", 35.139, 126.794, "2026-12-05 21:00", 1.0), ("광주 북구", 35.174, 126.912, "2026-12-05 21:00", 1.0),
    ("나주", 35.016, 126.711, "2026-12-05 21:00", 1.0), ("담양", 35.321, 126.988, "2026-12-05 21:00", 1.0),
    ("영광", 35.277, 126.512, "2026-12-05 21:00", 1.0), ("임실", 35.618, 127.289, "2026-12-05 20:37", 1.0),
    ("서귀포 남원읍 신례리", 33.282, 126.618, "2026-12-06 13:00", 4.3), ("서귀포 남원읍 하례리", 33.270, 126.594, "2026-12-06 13:33", 4.0),
    ("서귀포 남원읍 신흥리", 33.283, 126.700, "2026-12-06 13:00", 4.3), ("서귀포 표선면 가시리", 33.360, 126.756, "2026-12-06 13:31", 4.3),
    ("서귀포 표선면 토산리", 33.305, 126.758, "2026-12-06 13:00", 4.3), ("서귀포 성산읍 신풍리", 33.362, 126.874, "2026-12-06 13:00", 4.3),
    ("서귀포 중문동", 33.252, 126.425, "2026-12-06 13:00", 3.0), ("서귀포 법환동", 33.236, 126.512, "2026-12-06 13:00", 4.3),
    ("서귀포 치유의숲", 33.302, 126.548, "2026-12-06 13:00", 3.0),
]
# 우박 시각(KST)에 가장 가까운 6시간 분석 시각(UTC)
HAIL_TIMES = [pd.Timestamp("2026-12-05 12:00"), pd.Timestamp("2026-12-06 00:00"), pd.Timestamp("2026-12-06 06:00")]


def _r(x, nd=2):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def kst(t) -> str:
    return (pd.Timestamp(t) + KST).strftime("%m.%d %H시")


# ------------------------------------------------------------------ 문장
def sentences(res: dict) -> dict:
    o, s, reg, ln = res["obs"], res["series"], res["regression"], res["links"]
    win = s[o["start"]:o["end"] + " 18:00"]
    out = {}
    d0, d1 = pd.Timestamp(o["start"]), pd.Timestamp(o["end"])
    span = f"{d0.month}월 {d0.day}~{d1.day}일"
    rn_word = N.precip_word((o["rn_total"] - o["rn_normal"]) / max(np.std(list(o["rn_by_year"].values())[:-1]), 1e-6))
    out["obs"] = [
        f"{span} 전국(62개 지점) 강수량은 {o['rn_total']:.1f} mm로 같은 날짜 평년 {o['rn_normal']:.1f} mm의 {o['rn_ratio']:.0f}%, "
        f"12월 한 달 평년({o['rn_dec_month_normal']:.1f} mm)의 {o['rn_vs_dec_month']:.0f}%다({rn_word}). "
        f"{o['year0']}년 이후 같은 기간 {o['n_years']}개 해 중 많은 순 {o['rn_rank']}위"
        + (f"(이전 최다 {o['rn_prev_max']['year']}년 {o['rn_prev_max']['value']:.1f} mm)." if o["rn_rank"] == 1 else "."),
        f"일강수량 1 mm 이상인 날이 {o['n_days']}일 중 {o['wet_days']}일이다.",
        f"같은 기간 전국 평균기온 편차는 {N.num(o['ta_anom'], 1, '°C')} ({N.num(o['ta_sigma'], 1, 'σ')}, "
        f"{N.temp_word(o['ta_sigma'])}), 1979년 이후 높은 순 {o['ta_rank']}위.",
    ]
    imax = win.ivt.idxmax()
    nar = int((win.ivt >= AR_IVT).sum())
    tz = win.tcwv_z.max()
    out["moist"] = [
        f"한반도 상자(33~38.5°N, 124.5~130°E) 수증기 수송(IVT)은 {kst(imax)}(KST) {win.ivt.max():.0f} kg m⁻¹s⁻¹로 최대였고, "
        f"방향은 {win.ivt_dir[imax]:.0f}°(남서쪽에서 들어옴: 180~270°). 대기의 강 기준(250 이상)을 넘은 6시간 시각이 {nar}개({nar * 6}시간)다.",
        f"가강수량은 최대 {win.tcwv.max():.1f} mm, 평년(1991~2020 같은 날짜) 대비 최대 {N.num(tz, 1, 'σ')}.",
        f"한반도 850 hPa 남북풍 편차는 기간 평균 {N.num(win.v850_anom.mean(), 1, ' m/s')}(양: 남풍), 850 hPa 기온 편차 {N.num(win.t850_anom.mean(), 1, '°C')}.",
    ]
    up = res["upper"]
    out["circ"] = [
        f"500 hPa 고도(기간 평균): 한반도·일본 상자({up['ridge']['box'][0]:.0f}~{up['ridge']['box'][1]:.0f}°N, {up['ridge']['box'][2]:.0f}~{up['ridge']['box'][3]:.0f}°E) "
        f"{N.num(up['ridge']['anom'], 0, ' m')}({N.num(up['ridge']['sigma'], 1, 'σ')}, {up['ridge']['n']}개 해 중 높은 순 {up['ridge']['rank']}위), "
        f"몽골·바이칼 상자 {N.num(up['trough']['anom'], 0, ' m')}({N.num(up['trough']['sigma'], 1, 'σ')}, 낮은 순 {up['trough']['rank']}위). "
        "동쪽 상층 기압능과 서쪽 기압골 사이로 남서류가 한반도에 계속 들어오는 배치다. "
        f"과거 같은 창에서 기압능 지수와 11월 Niño3.4의 상관 r = {up['ridge']['r_nino']:+.2f}, 전국 강수와 r = {up['ridge']['r_rn']:+.2f}; "
        f"기압골 지수와 Niño3.4 r = {up['trough']['r_nino']:+.2f}, 강수와 r = {up['trough']['r_rn']:+.2f} (|r| ≥ 0.29면 5% 유의).",
        f"필리핀해(10~30°N, 120~150°E) 해면기압 편차 기간 평균 {N.num(ln['phil_sea_now'], 1, ' hPa')}, "
        f"1979년 이후 같은 날짜 {ln['n_years'] + 1}개 해 중 높은 순 {ln['phil_sea_rank']}위. 과거 같은 창에서 이 지수와 전국 강수의 상관 r = {ln['r_phil_rn']:+.2f}.",
        f"시베리아 고기압(40~60°N, 80~120°E) 해면기압 편차 {N.num(ln['siberian_high_now'], 1, ' hPa')}(높은 순 {ln['siberian_high_rank']}위), 과거 상관 r = {ln['r_sib_rn']:+.2f}.",
        f"동고서저 지수(일본 동쪽 − 중국 동부 해면기압 편차) 기간 평균 {N.num(win.east_west.mean(), 1, ' hPa')}: 양이면 한반도에 남풍 편차가 분다.",
        f"11월 Niño3.4와 같은 창 필리핀해 해면기압 편차의 과거 상관 r = {ln['r_nino_phil']:+.2f} "
        f"({'95% 수준에서 유의' if abs(ln['r_nino_phil']) >= 0.29 else '유의하지 않음'}, n = {ln['n_years']}).",
    ]
    hail = []
    for h in res["hail"]:
        t = pd.Timestamp(h["time"])
        word_t = ("상층 한기가 뚜렷함" if h["t500_z"] <= -1.5 else "상층이 다소 차가움" if h["t500_z"] <= -0.5
                  else "상층 기온은 평년 수준" if h["t500_z"] < 0.5 else "상층도 평년보다 따뜻함")
        word_c = "강한 불안정" if h["cape_max"] >= 1000 else "보통 불안정" if h["cape_max"] >= 300 else "약한 불안정"
        hail.append(f"{h['name']} {kst(t)}(KST, {h['src']}): MUCAPE 최대 {h['cape_max']:.0f} J/kg({word_c}), 500 hPa 기온 {h['t500']:.1f}°C"
                    f"({N.num(h['t500_z'], 1, 'σ')}, {word_t}), 700~500 hPa 기온감률 {h['lr']:.1f}°C/km({N.num(h['lr_z'], 1, 'σ')}), "
                    f"TT 지수 최대 {h['tt']:.0f}, 0°C 고도 {h['frz']:.0f} m, 850~250 hPa 연직 시어 {h['shear']:.0f} m/s, 가강수량 {h['tcwv']:.0f} mm.")
    out["hail"] = hail
    rr = reg.get("rn")
    fac = []
    if rr:
        fac.append(N.contribution_sentence(f"{span} 전국 강수", rr | {"observed": rr["anomaly"]}, " mm")
                   + f" (편차 기준: 1979~2025년 같은 창 평균 {rr['clim']:.1f} mm)")
    ec = reg["enso_composite"]
    fac.append(f"11월 Niño3.4 {ec['nino34_now']:+.2f}°C는 1979년 이후 {ec['nino34_rank']}위. 11월 Niño3.4 ≥ +1.0°C인 해"
               f"({len(ec['el_nino_years'])}개)의 같은 창 강수 평균 {ec['rn_el_nino']:.1f} mm, 중립 해 {ec['rn_neutral']:.1f} mm, 라니냐 해 {ec['rn_la_nina']:.1f} mm "
               f"(무작위 같은 수의 해로 엘니뇨 해만큼 많을 확률 {ec['p_el_nino_wetter'] * 100:.0f}%). 상관 r = {ec['r_nino_rn']:+.2f}.")
    pc = res["patterns"]
    fac.append(f"엘니뇨 회귀 패턴 × 이번 Niño3.4와 관측 편차의 공간상관(0~55°N, 100~180°E): 해면기압 {pc['msl']['pattern_corr']:+.2f}, "
               f"850 hPa 남북풍 {pc['v850']['pattern_corr']:+.2f}, 강수 {pc['tp']['pattern_corr']:+.2f}.")
    pw = res.get("pathway")
    if pw:
        ci = lambda v: f"{v[0]:+.1f}~{v[1]:+.1f}"
        fac.append(f"경로 분해(1979~{o['year0'] + pw['n_years'] - 1}, {pw['n_years']}개 해): 11월 Niño3.4가 1°C 높으면 같은 창 필리핀해 해면기압 편차가 "
                   f"{pw['a_nino_phil']:+.2f} hPa(90% {pw['a_ci'][0]:+.2f}~{pw['a_ci'][1]:+.2f}) 바뀌고, Niño3.4를 함께 고려해도 필리핀해 지수 1 hPa당 강수가 "
                   f"{pw['b_phil_rn']:+.1f} mm(90% {ci(pw['b_ci'])}) 바뀐다. 올해 Niño3.4(평균 대비 {pw['nino_dev']:+.1f}°C)로 기대되는 필리핀해 편차는 "
                   f"{pw['phil_expected_from_nino']:+.1f} hPa, 실제는 {pw['phil_now']:+.1f} hPa.")
        fac.append(f"엔소가 필리핀해 고기압을 거쳐 준 간접 기여 {pw['indirect']:+.1f} mm(90% {ci(pw['indirect_ci'])}), 그 밖의 직접 경로 {pw['direct']:+.1f} mm"
                   f"(90% {ci(pw['direct_ci'])}) — 관측 편차 {pw['obs_anom']:+.1f} mm.")
        fac.append(f"같은 창의 실제 순환으로 회귀하면(교차검증 R² {pw['circ_r2_cv']:.2f}) 필리핀해 고기압이 {pw['circ_phil']:+.1f} mm(90% {ci(pw['circ_phil_ci'])}), "
                   f"시베리아 고기압이 {pw['circ_sib']:+.1f} mm(90% {ci(pw['circ_sib_ci'])})를 설명한다. 실제 순환이 엘니뇨로 기대되는 것보다 "
                   f"{'강했다' if pw['phil_now'] > pw['phil_expected_from_nino'] else '약했다'}: 나머지는 날씨 변동(기압골 통과 등)이다.")
    mj = res.get("mjo")
    if mj:
        comp = pd.DataFrame(mj["composite"])
        wph = ", ".join(str(p) for p in mj["window_phases"]) or "–"
        txt = (f"MJO(실시간 OMI, {mj['data_end']}까지): 창 기간 위상 {wph}, 평균 진폭 {mj['window_mean_amp']:.2f}"
               f"({'활발' if (mj['window_mean_amp'] or 0) >= 1 else '약함(1 미만)'}), 진폭 1 이상인 날 {mj['strong_days']}일.")
        if len(comp):
            c5 = comp[comp.lag == 5].set_index("phase")
            cur_ph = [p for p in mj["window_phases"] if p in c5.index]
            if cur_ph:
                txt += " 1991년 이후 같은 계절 합성에서 이 위상 5일 뒤 전국 일강수 편차는 " + ", ".join(
                    f"위상 {p}: {c5.loc[p, 'mean']:+.2f} mm/일(n={int(c5.loc[p, 'n'])}, 무작위보다 많을 확률 {c5.loc[p, 'p_wet'] * 100:.0f}%)" for p in cur_ph) + "."
        txt += f" 진폭 1 이상인 날로 기대되는 창 강수 편차 합 {mj['expected_rn']:+.1f} mm({mj['expected_days']}일)."
        fac.append(txt)
    out["factor"] = fac
    return out


def chain(res: dict) -> list:
    """원인 사슬: 각 고리는 수치 조건을 만족할 때만 '확인됨'으로 표시한다."""
    reg, ln, s, o = res["regression"], res["links"], res["series"], res["obs"]
    win = s[o["start"]:o["end"] + " 18:00"]
    ec = reg["enso_composite"]
    pc = res["patterns"]
    sig = lambda r: abs(r) >= 0.29            # n≈47, 양측 5%
    items = [
        dict(key="enso", title="엘니뇨(열대 태평양 고온)", value=f"11월 Niño3.4 {ec['nino34_now']:+.1f}°C ({ec['nino34_rank']}위)",
             ok=ec["nino34_now"] >= 1.0),
        dict(key="phil", title="필리핀해 고기압성 편차", value=f"해면기압 {ln['phil_sea_now']:+.1f} hPa (높은 순 {ln['phil_sea_rank']}위), 엘니뇨와 r = {ln['r_nino_phil']:+.2f}",
             ok=ln["phil_sea_now"] > 0 and sig(ln["r_nino_phil"])),
        dict(key="south", title="남서풍·동고서저", value=f"850 hPa 남풍 편차 {win.v850_anom.mean():+.1f} m/s, 동고서저 {win.east_west.mean():+.1f} hPa, 엘니뇨 패턴 상관 {pc['v850']['pattern_corr']:+.2f}",
             ok=win.v850_anom.mean() > 0 and win.east_west.mean() > 0),
        dict(key="ar", title="대기의 강(수증기 수송)", value=f"IVT 최대 {win.ivt.max():.0f} kg m⁻¹s⁻¹, 가강수량 최대 {win.tcwv_z.max():+.1f}σ",
             ok=win.ivt.max() >= AR_IVT),
        dict(key="trough", title="상층 배치: 동쪽 기압능·서쪽 기압골",
             value=(f"500 hPa 한반도·일본 기압능 {res['upper']['ridge']['anom']:+.0f} m({res['upper']['ridge']['sigma']:+.1f}σ, 높은 순 {res['upper']['ridge']['rank']}위), "
                    f"몽골·바이칼 기압골 {res['upper']['trough']['anom']:+.0f} m({res['upper']['trough']['sigma']:+.1f}σ)"),
             ok=res["upper"]["ridge"]["sigma"] >= 1.0 and res["upper"]["trough"]["sigma"] <= -0.5),
        dict(key="rain", title="겨울철 이례적 다우·고온", value=f"강수 {o['rn_total']:.0f} mm (평년의 {o['rn_ratio']:.0f}%, {o['rn_rank']}위), 기온 {o['ta_anom']:+.1f}°C",
             ok=o["rn_ratio"] >= 200),
    ]
    mj = res.get("mjo")
    if mj:
        items.append(dict(key="mjo", title="MJO(열대 계절내 진동)", value=f"위상 {', '.join(map(str, mj['window_phases'])) or '–'}, 평균 진폭 {mj['window_mean_amp']:.2f}, 기대 강수 {mj['expected_rn']:+.1f} mm",
                          ok=(mj["window_mean_amp"] or 0) >= 1.0 and mj["expected_rn"] > 0))
    hmax = max(res["hail"], key=lambda h: h["cape_max"]) if res["hail"] else None
    if hmax:
        items.append(dict(key="hail", title="우박 뇌우(12.5~6)", value=f"MUCAPE 최대 {hmax['cape_max']:.0f} J/kg, 0°C 고도 {hmax['frz']:.0f} m",
                          ok=hmax["cape_max"] >= 1000))
    return items


# ------------------------------------------------------------------ 사이트 자료
def _crop(da: xr.DataArray, box=(-5, 55, 100, 190), step=1.0) -> xr.DataArray:
    s, n, w, e = box
    lat = np.arange(n, s - 0.01, -step)
    lon = np.arange(w, e + 0.01, step)
    return da.interp(lat=lat, lon=lon)


def frames_file(res: dict, t0: pd.Timestamp) -> dict:
    """3D 모식도 6시간 프레임(1° 격자, 100~190°E, 5°S~55°N)."""
    ds, an = res["ds"], res["an"]
    sel = slice(t0, None)
    d, a = ds.sel(time=sel), an.sel(time=sel)
    spec = {   # 이름: (자료, 양자화 간격, 기준값)
        "msl": (d.msl, 0.5, 1010.0), "u850": (d.u850, 0.25, 0.0), "v850": (d.v850, 0.25, 0.0),
        "ivt_u": (d.ivt_u, 5.0, 0.0), "ivt_v": (d.ivt_v, 5.0, 0.0), "tp6": (np.sqrt(d.tp6.clip(0)), 0.05, 0.0),
        "cape": (np.sqrt(d.cape.clip(0)), 0.25, 0.0), "t850a": (a.t850, 0.1, 0.0), "z500a": (a.z500, 2.0, 0.0),
        "u250": (d.u250, 0.5, 0.0), "v250": (d.v250, 0.5, 0.0), "msla": (a.msl, 0.2, 0.0), "t500": (d.t500, 0.25, -20.0),
        "t850": (d.t850, 0.25, 0.0),        # 비·눈 구분용 절대 기온(°C)
    }
    out = dict(times=[str(pd.Timestamp(t))[:16] for t in d.time.values], src=[str(x) for x in d.src.values],
               note="tp6, cape는 제곱근으로 양자화(값 = 해독값²)")
    for k, (da, sc, off) in spec.items():
        c = _crop(da)
        out[k] = grid(c.values, c.lat.values, c.lon.values, sc, off, pack=True, int8=True)
    sst = _crop(an.sst.isel(time=-1))
    out["ssta"] = grid(sst.values, sst.lat.values, sst.lon.values, 0.05, 0.0, pack=True, int8=True)
    orog = np.load(C.DATA / "episode" / "ifs" / "orog.npy")
    r0, c0 = int((90 - 55) / 0.25), int(100 / 0.25)
    o = orog[r0:r0 + 241, c0:c0 + 361]
    out["orog"] = grid(np.sqrt(np.clip(o, 0, None)), np.arange(55, -5.01, -0.25), np.arange(100, 190.01, 0.25), 0.3, 0.0,
                       pack=True, int8=True) | {"note": "지형 높이(m) = 해독값²"}
    return out


def maps_file(res: dict) -> dict:
    ds, an, o = res["ds"], res["an"], res["obs"]
    win = slice(o["start"], o["end"] + " 18:00")
    nday = o["n_days"]
    m = {
        "msla": an.msl.sel(time=win).mean("time"), "u850a": an.u850.sel(time=win).mean("time"),
        "v850a": an.v850.sel(time=win).mean("time"), "ivt_u": ds.ivt_u.sel(time=win).mean("time"),
        "ivt_v": ds.ivt_v.sel(time=win).mean("time"), "tp": ds.tp6.sel(time=win).sum("time") / nday,
        "tpa": an.tp6.sel(time=win).sum("time") / nday, "z500a": an.z500.sel(time=win).mean("time"),
        "t850a": an.t850.sel(time=win).mean("time"), "ssta": an.sst.isel(time=-1),
        "tcwv": ds.tcwv.sel(time=win).mean("time"),
    }
    m["ivt"] = np.hypot(m["ivt_u"], m["ivt_v"])
    sc = {"msla": 0.1, "u850a": 0.1, "v850a": 0.1, "ivt_u": 2.0, "ivt_v": 2.0, "ivt": 2.0, "tp": 0.1, "tpa": 0.1,
          "z500a": 1.0, "t850a": 0.1, "ssta": 0.05, "tcwv": 0.2}
    out = {}
    for k, da in m.items():
        c = _crop(da, (0, 60, 90, 190), 1.0)
        out[k] = grid(c.values, c.lat.values, c.lon.values, sc[k], 0.0, pack=True)
    for k, p in res["patterns"].items():          # 엘니뇨로 기대되는 편차(1.5°)와 t값
        e = p["expect"].sel(lat=slice(60, 0), lon=slice(90, 190))
        t = p["t"].sel(lat=slice(60, 0), lon=slice(90, 190))
        s_ = {"msl": 0.1, "v850": 0.1, "u850": 0.1, "tp": 0.05}[k]
        out[f"enso_{k}"] = grid(e.values, e.lat.values, e.lon.values, s_, 0.0, pack=True)
        out[f"enso_{k}_t"] = grid(t.values, t.lat.values, t.lon.values, 0.1, 0.0, pack=True)
    return out


def case_file(res: dict, sent: dict, chn: list) -> dict:
    s = res["series"]
    reg = res["regression"]
    return dict(
        generated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        title="2026년 12월 초 '겨울장마'와 우박: 원인 진단",
        sources=res["sources"], obs=res["obs"], stations=res["stations"], sentences=sent, chain=chn,
        hail_reports=[dict(name=n, lat=la, lon=lo, kst=t, cm=c) for n, la, lo, t, c in HAIL_REPORTS],
        hail_env=res["hail"], upper_low=res["upper_low"], upper=res["upper"],
        series=dict(times=[str(t)[:16] for t in s.index], **{c: [(_r(v) if c != "src" else v) for v in s[c].values]
                                                              for c in s.columns}),
        regression={k: v for k, v in reg.items() if k in ("rn", "ta")}, enso=reg["enso_composite"], links=res["links"],
        patterns={k: v["pattern_corr"] for k, v in res["patterns"].items()},
        ar_threshold=AR_IVT, validation=res.get("validation", []), pathway=res.get("pathway"), mjo=res.get("mjo"),
    )


# ------------------------------------------------------------------ 그림
def figures(res: dict) -> list:
    import matplotlib.pyplot as plt
    import cartopy.crs as ccrs
    import cartopy.feature as cfeature
    from ..common import setup_plot, savefig, diverging_cmap
    setup_plot()
    paths = []
    o, s = res["obs"], res["series"]
    # 그림 17: 관측과 수증기 수송
    fig, ax = plt.subplots(3, 1, figsize=(10, 8.4), sharex=False)
    d = pd.DataFrame(o["days"]).set_index("date")
    x = np.arange(len(d))
    ax[0].bar(x, d.rn, color="#257de0", label="전국 일강수량(ASOS 62개 지점)")
    ax[0].plot(x, d.rn_clim, color="#191919", lw=1, ls="--", label="평년(1991~2020)")
    ax0 = ax[0].twinx(); ax0.plot(x, d.ta_anom, color="#dc3c3d", marker="o", lw=1.5, label="기온 편차")
    ax0.axhline(0, color="#dc3c3d", lw=0.5); ax0.set_ylabel("기온 편차 (°C)")
    ax[0].set_xticks(x, [f"{pd.Timestamp(i).month}.{pd.Timestamp(i).day}" for i in d.index])
    ax[0].set_ylabel("mm/일"); ax[0].legend(loc="upper left", fontsize=8); ax0.legend(loc="upper right", fontsize=8)
    ax[0].set_title(f"(가) 전국 일강수량과 기온 편차 — {o['start']}~{o['end']} 합계 {o['rn_total']:.1f} mm (평년의 {o['rn_ratio']:.0f}%, {o['n_years']}개 해 중 {o['rn_rank']}위)")
    yrs = pd.Series(o["rn_by_year"])
    ax[1].bar(yrs.index, yrs.values, color=["#dc3c3d" if y == int(o["start"][:4]) else "#9aa5b1" for y in yrs.index])
    en = set(res["regression"]["enso_composite"]["el_nino_years"])
    for y in en:
        ax[1].text(y, yrs.get(y, 0) + 1, "E", ha="center", fontsize=7, color="#b45309")
    ax[1].set_ylabel("mm"); ax[1].set_title("(나) 해마다 같은 날짜 전국 강수량 (E: 11월 Niño3.4 ≥ +1.0°C)")
    t = s.index
    ax[2].fill_between(t, 0, s.ivt, color="#00b894", alpha=0.5, label="IVT (한반도 상자)")
    ax[2].axhline(AR_IVT, color="#00b894", ls="--", lw=1); ax[2].set_ylabel("kg m⁻¹s⁻¹")
    a2 = ax[2].twinx(); a2.plot(t, s.tcwv_z, color="#6a4ce2", lw=1.5, label="가강수량 표준화 편차"); a2.set_ylabel("σ")
    ifs0 = s.index[s.src == "IFS"]
    if len(ifs0):
        ax[2].axvspan(ifs0[0], ifs0[-1], color="#f2a600", alpha=0.08)
        ax[2].text(ifs0[0], ax[2].get_ylim()[1] * 0.92, " IFS 분석장", fontsize=8, color="#8a6100")
    ax[2].legend(loc="upper left", fontsize=8); a2.legend(loc="upper right", fontsize=8)
    ax[2].set_title("(다) 6시간 수증기 수송(IVT)과 가강수량 — 점선: 대기의 강 기준 250")
    paths.append(savefig(fig, "fig17_case_obs_ivt.png"))

    # 그림 18: 기간 평균 편차 지도
    mp = res["an_mean"]
    ds, an = res["ds"], res["an"]
    win = slice(o["start"], o["end"] + " 18:00")
    proj = ccrs.PlateCarree()
    fig, axs = plt.subplots(2, 2, figsize=(12, 8.4), subplot_kw=dict(projection=proj))
    ext = [95, 185, 0, 58]
    cm = diverging_cmap()
    panels = [
        ("(가) 해면기압 편차(색)·850 hPa 바람 편차", mp.msl, 8, "hPa", (an.u850.sel(time=win).mean("time"), an.v850.sel(time=win).mean("time"))),
        ("(나) 수증기 수송(IVT, 색·화살표) 기간 평균", np.hypot(ds.ivt_u.sel(time=win).mean("time"), ds.ivt_v.sel(time=win).mean("time")), None, "kg m⁻¹s⁻¹",
         (ds.ivt_u.sel(time=win).mean("time"), ds.ivt_v.sel(time=win).mean("time"))),
        ("(다) 500 hPa 고도 편차", an.z500.sel(time=win).mean("time"), 120, "m", None),
        ("(라) 엘니뇨로 기대되는 해면기압 편차(11월 Niño3.4 회귀)", res["patterns"]["msl"]["expect"], 8, "hPa", None),
    ]
    for axx, (ttl, da, vmax, unit, vec) in zip(axs.ravel(), panels):
        axx.set_extent(ext, proj)
        if vmax is None:
            im = axx.pcolormesh(da.lon, da.lat, da, cmap="YlGnBu", vmin=0, vmax=500, transform=proj, shading="auto")
        else:
            im = axx.pcolormesh(da.lon, da.lat, da, cmap=cm, vmin=-vmax, vmax=vmax, transform=proj, shading="auto")
        axx.add_feature(cfeature.COASTLINE.with_scale("50m"), lw=0.5)
        if vec is not None:
            u, v = vec
            sk = 6
            axx.quiver(u.lon[::sk], u.lat[::sk], u.values[::sk, ::sk], v.values[::sk, ::sk], transform=proj, scale=None, width=0.0025)
        plt.colorbar(im, ax=axx, shrink=0.75, label=unit)
        axx.set_title(ttl, fontsize=10)
    fig.suptitle(f"{o['start']}~{o['end']} 평균 (ERA5 → {res['sources']['ifs_start'] or '-'} 이후 IFS 분석장). 평년 1991~2020", fontsize=10)
    paths.append(savefig(fig, "fig18_case_maps.png"))

    # 그림 19: 기후인자 기여
    rr = res["regression"].get("rn")
    if rr:
        fig, ax = plt.subplots(1, 2, figsize=(12, 4.2))
        f = pd.DataFrame(rr["factors"])
        y = np.arange(len(f))
        ax[0].barh(y, f.contribution, color=["#dc3c3d" if v > 0 else "#257de0" for v in f.contribution])
        ax[0].errorbar(f.contribution, y, xerr=[f.contribution - f.lo, f.hi - f.contribution], fmt="none", ecolor="#191919")
        ax[0].set_yticks(y, f.label); ax[0].axvline(0, color="#191919", lw=0.6)
        ax[0].set_title(f"(가) 전국 강수 편차 {rr['anomaly']:+.1f} mm 중 인자별 기여(5~95%)\n교차검증 R² {rr['r2_cv']:.2f}, 잔차 {rr['residual']:+.1f} mm", fontsize=10)
        ax[0].set_xlabel("mm")
        ec = res["regression"]["enso_composite"]
        yy = pd.DataFrame(ec["years"])
        cur = int(o["start"][:4])
        ax[1].scatter(yy.nino34, yy.rn, c=["#dc3c3d" if v == cur else "#9aa5b1" for v in yy.year], s=[60 if v == cur else 18 for v in yy.year])
        for _, r in yy[(yy.rn > yy.rn.quantile(0.85)) | (yy.year == cur)].iterrows():
            ax[1].annotate(str(int(r.year)), (r.nino34, r.rn), fontsize=7, xytext=(3, 3), textcoords="offset points")
        ax[1].set_xlabel("11월 Niño3.4 편차 (°C)"); ax[1].set_ylabel("같은 날짜 전국 강수량 (mm)")
        ax[1].set_title(f"(나) 11월 Niño3.4와 {o['start'][5:]}~{o['end'][5:]} 전국 강수 (r = {ec['r_nino_rn']:+.2f}, 1979~{cur - 1})", fontsize=10)
        paths.append(savefig(fig, "fig19_case_factors.png"))
    return paths


def report(res: dict, sent: dict, chn: list, figs: list) -> str:
    o = res["obs"]
    li = lambda xs: "".join(f"<li>{x}</li>" for x in xs)
    rows = "".join(f"<tr><td>{c['title']}</td><td>{c['value']}</td><td>{'확인' if c['ok'] else '기준 미달'}</td></tr>" for c in chn)
    imgs = "".join(f'<figure><img src="figures/{p.name}" alt="{p.stem}" style="max-width:100%"></figure>' for p in figs)
    html = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>사례 보고서: 2026년 12월 초 겨울장마와 우박</title>
<style>body{{font-family:'Noto Sans KR',system-ui,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;line-height:1.65;color:#191919}}
table{{border-collapse:collapse}}td,th{{border-bottom:1px solid #ddd;padding:4px 8px;text-align:left}}h2{{margin-top:28px}}.s{{color:#666;font-size:.9em}}</style></head><body>
<h1>2026년 12월 초 '겨울장마'와 우박: 원인 진단</h1>
<p class="s">분석 기간 {o['start']}~{o['end']} · ERA5 {res['sources']['era5_end']} UTC까지, 그 뒤 ECMWF IFS 공개 분석장(0시간 예보) {res['sources']['ifs_end']} UTC까지 · 관측 기상청 ASOS · 평년 1991~2020.
문장은 모두 계산된 수치에서 규칙으로 만들었다.</p>
<h2>1. 관측</h2><ul>{li(sent['obs'])}</ul>
<h2>2. 수증기와 바람</h2><ul>{li(sent['moist'])}</ul>
<h2>3. 기압계</h2><ul>{li(sent['circ'])}</ul>
<h2>4. 우박 환경 (6시간 분석장, 보고 시각에 가장 가까운 시각)</h2><ul>{li(sent['hail'])}</ul>
<h2>5. 기후인자</h2><ul>{li(sent['factor'])}</ul>
<h2>6. 원인 사슬 점검</h2><table><tr><th>고리</th><th>수치</th><th>판정</th></tr>{rows}</table>
<h2>그림</h2>{imgs}
<h2>한계</h2><ul>
<li>12월 5일 이후는 ERA5가 아직 없어 ECMWF IFS 공개 자료의 0시간 예보(분석장)를 썼다. 두 자료가 겹치는 12월 4일 비교는 사이트 '방법' 칸에 있다. CAPE는 ERA5(CAPE)와 IFS(MUCAPE) 정의가 달라 두 구간을 바로 비교하지 않는다.</li>
<li>우박 지점·크기는 공개 보도·제보를 모은 값(근사)이며 기상 관측이 아니다.</li>
<li>회귀는 해마다 같은 날짜 10일 창 하나를 표본으로 쓴다(47개 해). 10일 강수는 내부 변동이 커서 설명력이 낮고, 기여도는 범위로 읽어야 한다. 상관은 인과가 아니다.</li>
<li>MJO는 실시간 OMI(1991년~)로 넣었지만 표본이 작고 이번 기간 진폭이 약했다. 인위적 온난화의 정량 귀속(모형 실험)은 하지 않았다.</li></ul>
</body></html>"""
    p = C.REPORTS / "case_2026-12_winter_rain.html"
    p.write_text(html)
    return str(p)


def run(res: dict, frames_from: pd.Timestamp) -> None:
    sent = sentences(res)
    chn = chain(res)
    SITE.mkdir(parents=True, exist_ok=True)
    n1 = _dump(case_file(res, sent, chn), SITE / "case.json")
    n2 = _dump(maps_file(res), SITE / "maps.json")
    n3 = _dump(frames_file(res, frames_from), SITE / "frames.json")
    log.info("사이트 자료: case %.0f kB, maps %.0f kB, frames %.0f kB", n1 / 1e3, n2 / 1e3, n3 / 1e3)
    figs = figures(res)
    log.info("보고서: %s", report(res, sent, chn, figs))
    out = C.OUT / "case_2026-12.json"
    out.write_text(json.dumps(case_file(res, sent, chn), ensure_ascii=False, indent=1, default=str))
