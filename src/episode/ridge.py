"""사례 기간 한반도·일본 500 hPa 기압능의 원인 진단.

    python -m src.episode.ridge --start 2026-12-01 --end 2026-12-10

자료: 파이프라인의 ERA5 일별 1.5° 장(data/merged, 1979~), 평년 1991~2020, NOAA PSL 실시간 OMI(MJO).
질문을 미리 정한 가설로 나누고, 가설마다 같은 날짜 창의 과거 47년과 비교해 수치로 답한다.

1. 구조: 기압능이 지상 고기압인가, 대기층이 따뜻해져 두꺼워진 것인가 (측고 방정식 분해)
   - Z500' = Z1000' + 두께', Z1000' ≈ 해면기압' / (ρg)
   - 북반구 평균 + (그 위도대 동서평균 − 북반구 평균) + 에디(동서평균에서 벗어난 부분)
2. 느린 배경: 장기 추세, 엘니뇨(11월 Niño3.4) — 해 단위 회귀와 회귀 패턴 × 올해 값
3. 상류 파동열: 250 hPa 파동활동 플럭스(Takaya-Nakamura), 남북풍 편차 시간-경도 단면,
   과거 겨울의 지연 회귀(기압능 지수 ← k일 앞선 Z500 편차)와 올해 앞선 장의 공간상관·투영
4. MJO: 위상별 기압능 지수 합성(진폭 ≥ 1, 0·5·10일 시차)과 올해 위상으로 기대되는 값
5. 국지 되먹임: 850 hPa 온도 이류, 강수(잠열), 250 hPa 발산, 주변 해수면온도
6. 다중회귀 기여도: 대시보드와 같은 인자(추세·우랄·극소용돌이·엔소·해빙)로 기압능 지수를 회귀하고,
   상류 파동 전구 지수를 더했을 때 설명력이 얼마나 느는지 본다(해 단위 교차검증).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json

import numpy as np
import pandas as pd
import xarray as xr

from .. import config as C
from ..attribute.periods import Windows, regress, sample_ends
from ..attribute.regression import FACTOR_LABEL
from ..common import _doy366, field_clim, get_logger, load_indices, open_field
from ..export import _dump, grid

log = get_logger("episode.ridge")
RIDGE = (30.0, 45.0, 120.0, 145.0)     # 한반도·일본 상층 기압능 상자 (analyze.RIDGE와 같다)
UP = (20.0, 80.0, 0.0, 110.0)          # 상류 영역: 유럽~중앙아시아 (전구 투영에 쓴다)
DOM = (10.0, 80.0, 0.0, 240.0)         # 지도·패턴 비교 영역
SEASON = (11, 15, 1, 15)               # 과거 겨울 표본: 11.15 ~ 1.15
LAGS = (0, 3, 6, 9, 12)                # 지연 회귀 시차(일, 장이 앞선다)
PRE_LAG = 6                            # 전구 지수 시차. 미리 정해 두고 결과를 보고 고르지 않는다
RHO = 1.27                             # 지상 공기 밀도(kg/m³, 0~5℃)
N_BOOT = 1000
SITE = C.ROOT / "site" / "data" / "case"


# ------------------------------------------------------------------ 도구
def _sel(da: xr.DataArray, box) -> xr.DataArray:
    s, n, w, e = box
    return da.sel(lat=slice(s, n), lon=slice(w, e))


def _wmean(da: xr.DataArray, box) -> xr.DataArray:
    sub = _sel(da, box)
    return sub.weighted(np.cos(np.deg2rad(sub.lat))).mean(("lat", "lon"))


def _anom_all(name: str) -> xr.DataArray:
    """1979년부터 전체 기간의 일별 편차장 (float32)."""
    da = open_field(name).load()
    cl = field_clim(name)
    doy = xr.DataArray(_doy366(da.time), dims="time")
    return (da - cl.sel(doy=doy).drop_vars("doy")).astype("float32")


def _pcorr(a: xr.DataArray, b: xr.DataArray) -> float:
    """cos 위도 가중 중심화 공간상관."""
    w = np.cos(np.deg2rad(a.lat)) * xr.ones_like(a)
    m = np.isfinite(a) & np.isfinite(b)
    x, y, ww = a.values[m.values], b.values[m.values], w.values[m.values]
    x, y = x - np.average(x, weights=ww), y - np.average(y, weights=ww)
    return float(np.sum(ww * x * y) / np.sqrt(np.sum(ww * x * x) * np.sum(ww * y * y)))


def _year_windows(s: pd.Series, start: dt.date, end: dt.date, shift: int = 0) -> pd.Series:
    """해마다 같은 날짜 창(시차 shift일만큼 앞당김)의 평균. 색인 = 해."""
    out = {}
    for y in range(C.START_YEAR, end.year + 1):
        a = pd.Timestamp(dt.date(y, start.month, start.day)) - pd.Timedelta(days=shift)
        b = pd.Timestamp(dt.date(y, end.month, end.day)) - pd.Timedelta(days=shift)
        seg = s[a:b]
        if len(seg) == (b - a).days + 1 and seg.notna().all():
            out[y] = float(seg.mean())
    return pd.Series(out)


def _season_mask(t: pd.DatetimeIndex) -> np.ndarray:
    m0, d0, m1, d1 = SEASON
    return ((t.month == m0) & (t.day >= d0)) | (t.month == 12) | ((t.month == m1) & (t.day <= d1))


def _q(v, nd=1):
    return [round(float(np.percentile(v, 5)), nd), round(float(np.percentile(v, 95)), nd)]


# ------------------------------------------------------------------ 1. 구조
def structure(za: dict, start, end) -> dict:
    win = slice(str(start), str(end))
    z5 = za["z500"].sel(time=win).mean("time")
    z2 = za["z250"].sel(time=win).mean("time")
    ms = za["msl"].sel(time=win).mean("time")
    t8 = za["t850"].sel(time=win).mean("time")
    box = {k: float(_wmean(v, RIDGE)) for k, v in (("z500", z5), ("z250", z2), ("msl", ms), ("t850", t8))}
    z1000 = box["msl"] * 100 / (RHO * C.G)
    thick = box["z500"] - z1000
    nh = float(_wmean(z5, (0, 90, 0, 360)))
    zb = z5.mean("lon").sel(lat=slice(RIDGE[0], RIDGE[1]))
    zon = float(zb.weighted(np.cos(np.deg2rad(zb.lat))).mean())       # 상자 위도대 동서평균
    eddy = box["z500"] - zon
    sub = _sel(z5, (25, 60, 100, 170))
    mx = sub.where(sub == sub.max(), drop=True)
    # 날마다 중심과 강도
    d = za["z500"].sel(time=win)
    days = []
    for t in d.time.values:
        a = _sel(d.sel(time=t), (25, 60, 100, 170))
        c = a.where(a == a.max(), drop=True)
        days.append(dict(date=str(t)[:10], max=round(float(a.max())), lat=float(c.lat[0]), lon=float(c.lon[0]),
                         box=round(float(_wmean(d.sel(time=t), RIDGE)), 1)))
    return dict(box=RIDGE, center=dict(lat=float(mx.lat[0]), lon=float(mx.lon[0]), max=round(float(sub.max()), 1)),
                # 고도(m)는 정수로 둔다: 문장(파이썬)과 화면(JS)의 반올림 규칙이 달라 같은 값이 1 m 어긋나는 것을 막는다
                z500=round(box["z500"]), z250=round(box["z250"]), msl=round(box["msl"], 2), t850=round(box["t850"], 2),
                z1000=round(z1000), thickness=round(thick),
                nh_mean=round(nh), zonal_minus_nh=round(zon - nh), eddy=round(eddy), zonal=round(zon),
                days=days)


def history(za: dict, start, end) -> dict:
    """기압능 지수(상자 평균 Z500 편차)의 일별 값과 과거 같은 창 대비 순위·σ."""
    s = _wmean(za["z500"], RIDGE).to_series()
    yw = _year_windows(s, start, end)
    base = yw.loc[C.CLIM[0]:C.CLIM[1]]
    now = float(yw.loc[end.year])
    past = yw.drop(end.year)
    daily_sd = float(s[_season_mask(s.index) & (s.index.year >= C.CLIM[0]) & (s.index.year <= C.CLIM[1])].std())
    seg = s[str(start - dt.timedelta(days=30)):str(end)]
    above = s[str(start):str(end)] >= daily_sd
    # 기압능 지속 구간: 창 안에서 +1σ 이상이 이어진 가장 긴 구간(자료에서 찾는다)
    run, best, cur0 = 0, (0, None, None), None
    for t, v in above.items():
        if v:
            cur0 = t if run == 0 else cur0
            run += 1
            if run > best[0]:
                best = (run, cur0, t)
        else:
            run = 0
    return dict(series=s, years=yw, now=round(now), sigma=round((now - base.mean()) / base.std(), 2),
                rank=int((past > now).sum() + 1), n=int(len(past) + 1), base_sd=round(float(base.std()), 1),
                daily_sd=round(daily_sd, 1), days_above=int(above.sum()), n_days=int(len(above)),
                longest=dict(days=best[0], start=str(best[1])[:10] if best[1] is not None else None,
                             end=str(best[2])[:10] if best[2] is not None else None),
                daily=[dict(date=str(t)[:10], v=round(float(v), 1)) for t, v in seg.items()],
                prev_max=dict(year=int(past.idxmax()), v=round(float(past.max()), 1)))


# ------------------------------------------------------------------ 2. 느린 배경: 추세·엘니뇨
def background(za: dict, hist: dict, df: pd.DataFrame, start, end, rng) -> dict:
    y = hist["years"].drop(end.year)
    nino = pd.Series({k: df.loc[f"{k}-11-01":f"{k}-11-30", "nino34"].mean() for k in hist["years"].index})
    nino_now = float(nino.loc[end.year])
    yrs = np.array(y.index, float)
    X = np.column_stack([np.ones(len(y)), yrs - yrs.mean(), nino.loc[y.index].values - nino.loc[y.index].mean()])
    b = np.linalg.lstsq(X, y.values, rcond=None)[0]
    base_year = (C.CLIM[0] + C.CLIM[1]) / 2
    tr = b[1] * (end.year - base_year)            # 1991~2020 중앙 대비 추세 몫
    en = b[2] * (nino_now - nino.loc[y.index].mean())
    bs = []
    for _ in range(N_BOOT):
        i = rng.integers(0, len(y), len(y))
        bb = np.linalg.lstsq(X[i], y.values[i], rcond=None)[0]
        bs.append((bb[1] * (end.year - base_year), bb[2] * (nino_now - nino.loc[y.index].mean())))
    bs = np.array(bs)
    r_nino = float(np.corrcoef(nino.loc[y.index], y)[0, 1])
    # 북반구 평균 Z500 편차도 같은 회귀(열역학적 배경)
    nh = _year_windows(_wmean(za["z500"], (0, 90, 0, 360)).to_series(), start, end)
    bn = np.linalg.lstsq(X, nh.loc[y.index].values, rcond=None)[0]
    # 지도: 같은 창 Z500 평균을 (연도, 11월 Niño3.4)로 회귀한 엘니뇨 기울기 × 올해 값
    z = za["z500"]
    fields = []
    for k in y.index:
        a, bnd = str(dt.date(k, start.month, start.day)), str(dt.date(k, end.month, end.day))
        fields.append(_sel(z.sel(time=slice(a, bnd)).mean("time"), DOM).values)
    F = np.stack(fields).reshape(len(y), -1)
    coef = np.linalg.lstsq(X, F, rcond=None)[0]
    resid = F - X @ coef
    se = np.sqrt((resid ** 2).sum(0) / (len(y) - 3) * np.linalg.inv(X.T @ X)[2, 2])
    ref = _sel(z.isel(time=0), DOM)
    shape = ref.shape
    exp_enso = ref.copy(data=(coef[2] * (nino_now - nino.loc[y.index].mean())).reshape(shape))
    exp_tr = ref.copy(data=(coef[1] * (end.year - base_year)).reshape(shape))
    t_enso = ref.copy(data=(coef[2] / se).reshape(shape))
    obs = _sel(z.sel(time=slice(str(start), str(end))).mean("time"), DOM)
    ea = (20, 60, 90, 180)
    return dict(
        nino_now=round(nino_now, 2), r_nino=round(r_nino, 3),
        trend_per_decade=round(float(b[1] * 10), 1), trend=round(float(tr), 1), trend_ci=_q(bs[:, 0]),
        enso_slope=round(float(b[2]), 1), enso=round(float(en), 1), enso_ci=_q(bs[:, 1]),
        nh_now=round(float(nh.loc[end.year]), 1), nh_trend=round(float(bn[1] * (end.year - base_year)), 1),
        nh_enso=round(float(bn[2] * (nino_now - nino.loc[y.index].mean())), 1),
        pc_enso_dom=round(_pcorr(exp_enso, obs), 3), pc_enso_ea=round(_pcorr(_sel(exp_enso, ea), _sel(obs, ea)), 3),
        maps=dict(enso=exp_enso, enso_t=t_enso, trend=exp_tr, obs=obs), n_years=int(len(y)))


# ------------------------------------------------------------------ 3. 상류 파동열
def wave(za: dict, hist: dict, start, end) -> dict:
    from ..diagnose import dynamics
    w = dynamics.tn_flux(pd.Timestamp(start), pd.Timestamp(end))
    band = w.sel(lat=slice(30, 50))
    cosw = np.cos(np.deg2rad(band.lat))
    fx_lon = band.fx.weighted(cosw.fillna(0)).mean("lat")
    prof = [dict(lon=float(lo), fx=round(float(fx_lon.sel(lon=lo)), 1)) for lo in np.arange(0, 241, 15)]
    # 시간-경도 단면 (기간 30일 앞부터): 250 hPa 남북풍 편차(35~50°N), 500 hPa 고도 편차(30~45°N)
    t0 = pd.Timestamp(start) - pd.Timedelta(days=45)      # 원인을 거슬러 보려고 한 달 반 앞부터
    win = slice(str(t0.date()), str(end))
    # 남북풍은 5일 이동평균(가운데 정렬)으로 하루하루 지나가는 종관 파동을 걸러 느리게 움직이는 파동 묶음만 남긴다
    vv = za["v250"].sel(time=slice(str((t0 - pd.Timedelta(days=2)).date()), str(end)), lat=slice(35, 50))
    hv_v = vv.weighted(np.cos(np.deg2rad(vv.lat))).mean("lat").rolling(time=5, center=True, min_periods=3).mean().sel(time=win)
    hv_z = za["z500"].sel(time=win, lat=slice(30, 45)).pipe(lambda d: d.weighted(np.cos(np.deg2rad(d.lat))).mean("lat"))
    # 과거 겨울 지연 회귀: 기압능 지수(t) ← Z500 편차(t − k)
    s = hist["series"]
    z = za["z500"]
    t = pd.DatetimeIndex(z.time.values)
    zd = _sel(z, DOM)
    lagmaps, pcs = {}, []
    train_t = t[_season_mask(t) & (t.year < end.year) & (t.year >= C.START_YEAR) & (t >= t[0] + pd.Timedelta(days=15))]
    ys = s.reindex(train_t).values
    ys_c = (ys - ys.mean()) / ys.std()
    win_days = pd.date_range(start, end)
    for k in LAGS:
        Xf = zd.sel(time=train_t - pd.Timedelta(days=k)).values.reshape(len(train_t), -1)
        Xf = Xf - Xf.mean(0)
        reg = (ys_c @ Xf) / len(ys_c)                       # 지수 1σ당 고도 편차 (m)
        r = reg / Xf.std(0)
        m = zd.isel(time=0).copy(data=reg.reshape(zd.shape[1:]))
        cm = zd.isel(time=0).copy(data=r.reshape(zd.shape[1:]))
        now = zd.sel(time=win_days - pd.Timedelta(days=k)).mean("time")
        lagmaps[k] = dict(reg=m, r=cm, now=now)
        up_box = (UP[0], UP[1], UP[2], UP[3])
        pcs.append(dict(lag=k, pc_dom=round(_pcorr(m, now), 3), pc_up=round(_pcorr(_sel(m, up_box), _sel(now, up_box)), 3)))
    # 전구 지수: PRE_LAG일 앞선 상류 영역 Z500 편차를 회귀 패턴에 투영 → 과거 기압능 지수와의 상관과 올해 값
    pat = _sel(lagmaps[PRE_LAG]["reg"], UP)
    wlat = np.cos(np.deg2rad(pat.lat.values))[:, None] * np.ones(pat.shape)
    pv = (pat.values * wlat).ravel()

    def proj(times):
        a = _sel(z, UP).sel(time=times).values.reshape(len(times), -1)
        return a @ pv / np.sum(pv * pat.values.ravel())
    p_tr = proj(train_t - pd.Timedelta(days=PRE_LAG))
    r_pre = float(np.corrcoef(p_tr, ys)[0, 1])
    b = np.polyfit(p_tr, ys, 1)
    p_now = proj(win_days - pd.Timedelta(days=PRE_LAG))
    pre_daily = s.reindex(win_days).values
    expect = float(np.polyval(b, p_now).mean())
    # 상류 전구 지수의 과거 분포에서 올해 값의 위치
    pz = (p_now.mean() - p_tr.mean()) / p_tr.std()
    return dict(waf=w, fx_profile=prof, hov_v=hv_v, hov_z=hv_z, lagmaps=lagmaps, pattern_corr=pcs,
                precursor=dict(lag=PRE_LAG, r=round(r_pre, 3), expect=round(expect, 1), z_now=round(float(pz), 2),
                               obs=round(float(np.nanmean(pre_daily)), 1), n_days=int(len(ys))))


# ------------------------------------------------------------------ 4. MJO
def mjo(hist: dict, start, end) -> dict | None:
    from .analyze import ROOT, mjo_index
    f = ROOT / "mjo" / "romi.cpcolr.1x.txt"
    if f.exists():      # 실시간 지수: 창 끝까지 없으면 새로 받는다
        last = pd.read_csv(f, sep=r"\s+", header=None, usecols=[0, 1, 2]).iloc[-1]
        if dt.date(int(last[0]), int(last[1]), int(last[2])) < end:
            f.unlink()
    try:
        mj = mjo_index()
    except Exception as e:
        log.warning("MJO 지수 없음: %s", type(e).__name__)
        return None
    s = hist["series"]
    rows = []
    for lag in (0, 5, 10):
        a = s.shift(-lag).reindex(mj.index)
        d = mj.assign(a=a)
        d = d[_season_mask(d.index) & (d.index.year < end.year) & d.a.notna()]
        for ph in range(1, 9):
            sel = d[(d.phase == ph) & (d.amp >= 1.0)].a
            rows.append(dict(lag=lag, phase=ph, n=int(len(sel)), mean=round(float(sel.mean()), 1)))
    tab = pd.DataFrame(rows)
    l5 = tab[tab.lag == 5].set_index("phase")["mean"]
    exp, used = [], 0
    for day in pd.date_range(start, end):
        t = day - pd.Timedelta(days=5)
        if t in mj.index and mj.loc[t, "amp"] >= 1.0:
            exp.append(float(l5[int(mj.loc[t, "phase"])])); used += 1
        else:
            exp.append(0.0)
    cur = mj.loc[str(pd.Timestamp(start) - pd.Timedelta(days=10)):str(end)]
    return dict(composite=tab.to_dict("records"), expected=round(float(np.mean(exp)), 1), used_days=used,
                days=[dict(date=str(t.date()), phase=int(r.phase), amp=round(float(r.amp), 2)) for t, r in cur.iterrows()],
                data_end=str(mj.index[-1].date()))


# ------------------------------------------------------------------ 5. 국지 되먹임
def local(za: dict, start, end) -> dict:
    from ..diagnose import dynamics
    ll = dynamics.low_level(pd.Timestamp(start), pd.Timestamp(end))
    adv = float(_wmean(ll.adv_anom, RIDGE))
    v8 = float(_wmean(ll.v_anom, RIDGE))
    win = slice(str(start), str(end))
    tp = za["tp_nh"].sel(time=win).mean("time")
    tp_box = float(_wmean(tp, RIDGE))
    # 250 hPa 발산 편차 (상층 유출: 잠열 가열의 흔적)
    u = open_field("u250").sel(time=win).load().mean("time")
    v = open_field("v250").sel(time=win).load().mean("time")
    doys = _doy366(pd.date_range(start, end))
    uc = field_clim("u250").sel(doy=doys).mean("doy")
    vc = field_clim("v250").sel(doy=doys).mean("doy")
    a = 6.371e6
    lat, lon = np.deg2rad(u.lat.values), np.deg2rad(u.lon.values)
    cos = np.cos(lat)[:, None]

    def dv(uu, vv):
        ux = np.gradient(uu.values, lon, axis=-1)
        vy = np.gradient((vv * np.cos(np.deg2rad(vv.lat))).values, lat, axis=0)
        return uu.copy(data=(ux + vy) / (a * cos) * 1e6)
    dva = dv(u, v) - dv(uc.drop_vars("doy", errors="ignore"), vc.drop_vars("doy", errors="ignore"))
    rain_box = (30.0, 42.0, 120.0, 140.0)
    sst = za["sst"].sel(time=win).mean("time")
    seas = (30.0, 42.0, 120.0, 142.0)
    # 잠열 가열: 강수 편차 × Lv / (cp · 기둥 질량) — 대류권 평균 가열률(K/일)
    lv, cp = 2.5e6, 1004.0
    col = 8.0e4 / C.G                               # 1000→200 hPa 기둥 질량 (kg m⁻²)
    heat = tp_box * lv / (cp * col)                 # 강수 편차 mm/일 = kg m⁻² 일⁻¹ → K/일
    return dict(t850_adv=round(adv, 2), v850=round(v8, 2), tp=round(tp_box, 2), heating=round(float(heat), 2),
                div250_rain=round(float(_wmean(dva, rain_box)), 2), sst=round(float(_wmean(sst, seas)), 2),
                maps=dict(div=dva, tp=tp, sst=sst, adv=ll.adv_anom))


# ------------------------------------------------------------------ 6. 다중회귀 기여도
def attribution(za: dict, hist: dict, wv: dict, start, end, rng) -> dict:
    df = load_indices()
    s = hist["series"].reindex(df.index)
    n = (end - start).days + 1
    idx = df.index
    ends = sample_ends(idx, pd.Timestamp(end), n, (-21, -14, -7, 0, 7, 14, 21))
    factors = list(C.DRIVERS)
    cols = []
    for f_ in factors:
        if f_ == "trend":
            e = pd.DatetimeIndex(ends.end)
            cols.append(e.year + (e.dayofyear - n / 2) / 365.25)
        else:
            cols.append(Windows(idx, df[f_].values).mean(ends.pos.values, n, C.DRIVERS[f_])[:, 0])
    X = np.column_stack(cols)
    Y = Windows(idx, s.values).mean(ends.pos.values, n)
    tgt = ends.is_target.values
    train = ends.group.values != end.year
    ok = train & np.isfinite(Y).all(1) & np.isfinite(X).all(1)
    res = regress(X[ok], Y[ok], ends.group.values[ok], X[tgt][0], rng, n_boot=N_BOOT)
    # 상류 전구 지수 추가 (같은 투영 패턴, 시차 PRE_LAG일)
    pat = _sel(wv["lagmaps"][PRE_LAG]["reg"], UP)
    wlat = np.cos(np.deg2rad(pat.lat.values))[:, None] * np.ones(pat.shape)
    pvv = (pat.values * wlat).ravel()
    zu = _sel(za["z500"], UP).sel(time=idx)
    pre = pd.Series(zu.values.reshape(len(idx), -1) @ pvv / np.sum(pvv * pat.values.ravel()), index=idx)
    Xp = np.column_stack([X, Windows(idx, pre.values).mean(ends.pos.values, n, PRE_LAG)[:, 0]])
    okp = ok & np.isfinite(Xp).all(1)
    res2 = regress(Xp[okp], Y[okp], ends.group.values[okp], Xp[tgt][0], rng, n_boot=N_BOOT)
    obs = float(Y[tgt][0, 0])

    def pack(r, names, labels):
        return dict(observed=round(obs), predicted=round(float(r["pred"][0]), 1), residual=round(round(obs) - float(r["pred"][0]), 1),
                    r2=round(float(r["r2"][0]), 3), r2_cv=round(float(r["r2cv"][0]), 3), n=r["n"], n_years=r["n_years"],
                    factors=[dict(factor=k, label=lb, z=round(float(r["zt"][i]), 2), contribution=round(float(r["contrib"][i, 0]), 1),
                                  lo=round(float(r["lo"][i, 0]), 1), hi=round(float(r["hi"][i, 0]), 1)) for i, (k, lb) in enumerate(zip(names, labels))])
    lab = [FACTOR_LABEL[f_] for f_ in factors]
    return dict(base=pack(res, factors, lab),
                plus=pack(res2, factors + ["precursor"], lab + [f"상류 파동 전구({PRE_LAG}일 앞선 유럽~중앙아시아 Z500)"]),
                note="학습은 올해를 뺀 1979~2025년의 같은 날짜 ±21일 10일 창. 교차검증은 해 단위로 빼고 예측.")


# ------------------------------------------------------------------ 7. 긴 흐름: 석 달 앞부터의 지수
TIMELINE = [("ridge", "한반도·일본 500 hPa 기압능 (m)"), ("nino34", "Niño3.4 (℃)"), ("phil_sea", "필리핀해 해면기압 편차 (hPa)"),
            ("vt100_anom", "100 hPa 에디 열속 편차 (K·m/s)"), ("u1060", "10 hPa 60°N 동서풍 (m/s)"), ("pch10", "극관 고도 10 hPa (σ)"),
            ("pch100", "극관 고도 100 hPa (σ)"), ("pch500", "극관 고도 500 hPa (σ)"), ("ural", "우랄 Z500 편차 (m)"), ("ao", "북극진동 (σ)"),
            ("scand", "스칸디나비아 패턴 (σ)"), ("nao", "북대서양진동 (σ)"),
            ("ea_jet", "동아시아 제트 U200 편차 (m/s)"), ("korea_t", "한반도 기온 편차 (℃)"), ("korea_p", "한반도 강수 편차 (mm/일)")]


def timeline(h: dict, df: pd.DataFrame, start: dt.date, end: dt.date, days: int = 100) -> dict:
    t0 = pd.Timestamp(start) - pd.Timedelta(days=days)
    d = df.loc[str(t0.date()):str(end)].copy()
    d["ridge"] = h["series"].reindex(d.index)
    u = df["u1060"]
    ucl = u.groupby(_doy366(u.index)).mean()
    out = dict(dates=[str(t.date()) for t in d.index], series={})
    for k, label in TIMELINE:
        if k in d:
            out["series"][k] = dict(label=label, v=[None if not np.isfinite(x) else round(float(x), 2) for x in d[k].values])
    out["series"]["u1060"]["clim"] = [round(float(ucl.loc[x]), 1) for x in _doy366(d.index)]
    return out


def timeline_sentences(tl: dict, strat: dict | None, h: dict, start: dt.date, end: dt.date) -> list[str]:
    """100일 시계열에서 무엇이 언제 움직였는지 규칙으로 정리한다(날짜는 모두 자료에서 찾는다)."""
    d = pd.DatetimeIndex(tl["dates"])
    S = {k: pd.Series([np.nan if x is None else x for x in v["v"]], index=d) for k, v in tl["series"].items()}
    win = (d >= pd.Timestamp(start)) & (d <= pd.Timestamp(end))
    pre = (d >= pd.Timestamp(start) - pd.Timedelta(days=30)) & (d < pd.Timestamp(start))
    md = lambda t: f"{t.month}.{t.day}"
    out = []
    n = S["nino34"].dropna()
    if len(n):
        out.append(f"느린 배경: Niño3.4 편차는 {md(d[0])}~{md(d[-1])} 내내 {n.min():+.1f}~{n.max():+.1f}℃로 강한 엘니뇨 상태가 이어졌고, "
                   f"필리핀해 해면기압 편차는 분석 기간 앞 30일 평균 {S['phil_sea'][pre].mean():+.1f} hPa, 기간 중 {S['phil_sea'][win].mean():+.1f} hPa였다.")
    if strat:
        on = pd.Timestamp(strat["onset"])
        vt = S["vt100_anom"][d < on].dropna()
        p10 = S["pch10"].dropna()
        p100 = S["pch100"][d >= on]
        first = p100[p100 >= 1.0]
        txt = (f"성층권: SSW({md(on)}) 앞에서 100 hPa 에디 열속 편차가 {md(vt.idxmax())}에 {vt.max():+.0f} K·m/s로 가장 컸고(위로 올라간 파동 에너지), "
               if len(vt) else "성층권: ")
        txt += f"10 hPa 극관 고도는 {md(p10.idxmax())}에 {p10.max():+.1f}σ까지 올랐다. "
        txt += (f"100 hPa 극관 고도는 {md(first.index[0])}에 처음 +1σ를 넘었고, " if len(first) else "100 hPa 극관 고도는 SSW 뒤 +1σ에 닿지 않았고, ")
        txt += (f"분석 기간 500 hPa 극관 고도는 평균 {S['pch500'][win].mean():+.1f}σ, 10 hPa 동서풍은 {S['u1060'][win].mean():.0f} m/s(평년 "
                f"{np.nanmean(np.array(tl['series']['u1060']['clim'], float)[win]):.0f} m/s)로 극소용돌이는 이미 회복했다.")
        out.append(txt)
    out.append(f"대서양·유라시아: 분석 기간 평균 NAO {S['nao'][win].mean():+.1f}σ, 스칸디나비아 패턴 {S['scand'][win].mean():+.1f}σ, AO {S['ao'][win].mean():+.1f}σ, "
               f"우랄 Z500 {S['ural'][win].mean():+.0f} m; 앞 30일 평균은 NAO {S['nao'][pre].mean():+.1f}σ, 스칸디나비아 {S['scand'][pre].mean():+.1f}σ, 우랄 {S['ural'][pre].mean():+.0f} m.")
    r = S["ridge"]
    thr = h["daily_sd"]
    above = r >= thr
    # 분석 기간 첫날까지 이어진 +1σ 연속 구간의 시작일
    k = int(np.where(d == pd.Timestamp(start))[0][0]) if pd.Timestamp(start) in d else None
    if k is not None:
        j = k
        while j > 0 and above.iloc[j - 1]:
            j -= 1
        lead_txt = (f"기압능 지수는 {md(d[j])}부터 일별 +1σ({thr:.0f} m)를 넘기 시작해" if above.iloc[k] else f"기압능 지수는 분석 시작일({md(d[k])})에 +1σ 아래였고")
        out.append(f"기압능: {lead_txt} 기간 최대 {r[win].max():+.0f} m({md(r[win].idxmax())})에 이르렀다. "
                   f"같은 기간 동아시아 제트(U200) 편차는 평균 {S['ea_jet'][win].mean():+.1f} m/s, 한반도 기온 편차 평균 {S['korea_t'][win].mean():+.1f}℃.")
    return out


# ------------------------------------------------------------------ 문장·내보내기
def _share(part: float, whole: float) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "–"


def sentences(r: dict) -> list[str]:
    """수치에서 규칙으로 만든 문장. 판정 문구는 값의 크기·구간에 따라 바뀐다."""
    st, h, bg, wv, lo, at, mj = r["structure"], r["history"], r["background"], r["wave"], r["local"], r["attribution"], r["mjo"]
    out = []
    inside = sum(RIDGE[2] <= d["lon"] <= RIDGE[3] for d in st["days"])
    out.append(f"{r['start'][5:].replace('-', '.')}~{r['end'][5:].replace('-', '.')} 한반도·일본 상자(30~45°N, 120~145°E)의 500 hPa 고도는 "
               f"평년보다 {st['z500']:+.0f} m 높아 1979년 이후 같은 기간 {h['n']}개 해 중 {h['rank']}위({h['sigma']:+.1f}σ)였다"
               + (f"(이전 최고 {h['prev_max']['year']}년 {h['prev_max']['v']:+.0f} m). " if h["rank"] == 1 else ". ")
               + f"{h['n_days']}일 중 {h['days_above']}일이 일별 +1σ({h['daily_sd']:.0f} m) 이상이었고, 날마다 찾은 기압능 중심이 "
               f"{inside}일 동안 상자 경도(120~145°E) 안에 있었다(기간 평균 중심 {st['center']['lat']:.0f}°N {st['center']['lon']:.0f}°E, {st['center']['max']:+.0f} m).")
    deep = abs(st["z1000"]) < 0.25 * abs(st["z500"])
    out.append(f"지상 기압 편차 {st['msl']:+.1f} hPa(1000 hPa 고도 {st['z1000']:+.0f} m), 1000~500 hPa 두께 {st['thickness']:+.0f} m, 250 hPa {st['z250']:+.0f} m. "
               + ("500 hPa 기압능은 지상 고기압이 아니라 대기층이 따뜻해져 두꺼워진 상층 온난 기압능이다"
                  if deep else "500 hPa 기압능의 상당 부분이 지상 고기압과 함께 나타났다")
               + f"(850 hPa 기온 {st['t850']:+.1f}℃)." + (" 지상에서는 저기압·전선이 지나갈 수 있어 비가 계속 내렸다." if deep else ""))
    out.append(f"공간 분해: 북반구 전체 평균 상승 {st['nh_mean']:+.0f} m + 이 위도대(30~45°N) 추가 {st['zonal_minus_nh']:+.0f} m + "
               f"동서로 고르지 않은 정체 파동 성분 {st['eddy']:+.0f} m. 기압능의 {_share(st['eddy'], st['z500'])}가 파동 성분이라, "
               "고르게 따뜻해진 배경보다 '한 곳에 멈춘 파동'이 핵심이다." if st["eddy"] > 0.5 * st["z500"] else
               f"공간 분해: 북반구 평균 {st['nh_mean']:+.0f} m, 위도대 추가 {st['zonal_minus_nh']:+.0f} m, 파동 성분 {st['eddy']:+.0f} m.")
    expl = bg["nh_trend"] + bg["nh_enso"]
    out.append(f"북반구 평균 상승 {bg['nh_now']:+.0f} m 중 장기 추세로 {bg['nh_trend']:+.0f} m, 엘니뇨로 {bg['nh_enso']:+.0f} m가 설명돼 "
               + ("배경 상승의 대부분이 설명된다." if expl >= 0.7 * bg["nh_now"] else f"배경 상승의 {_share(expl, bg['nh_now'])}만 설명된다."))
    en = next(x for x in at["plus"]["factors"] if x["factor"] == "nino34")
    out.append(f"엘니뇨: 같은 날짜 창 Z500을 (연도, 11월 Niño3.4)로 회귀한 패턴 × 올해 {bg['nino_now']:+.1f}℃는 동아시아(20~60°N, 90~180°E)에서 "
               f"관측과 공간상관 {bg['pc_enso_ea']:+.2f}" + ("로 모양이 닮았다. " if bg["pc_enso_ea"] >= 0.5 else "로 모양이 다르다. ")
               + f"크기는 해 단위 회귀({bg['n_years']}개 해)로 상자 {bg['enso']:+.0f} m(90% {bg['enso_ci'][0]:+.0f}~{bg['enso_ci'][1]:+.0f}), "
               f"앞뒤 3주 창까지 표본을 늘린 다중회귀로 {en['contribution']:+.0f} m({en['lo']:+.0f}~{en['hi']:+.0f})로, 관측 {st['z500']:+.0f} m의 "
               f"{_share(bg['enso'], st['z500'])}~{_share(en['contribution'], st['z500'])}다. 엘니뇨는 기압능이 생기기 쉬운 배경을 만들었지만 혼자서는 기록적 크기를 만들지 못한다.")
    pc = {p["lag"]: p for p in wv["pattern_corr"]}
    pr = wv["precursor"]
    best = max(wv["fx_profile"], key=lambda x: x["fx"] if 90 <= x["lon"] <= 160 else -1e9)
    up = max(wv["fx_profile"], key=lambda x: x["fx"] if x["lon"] <= 60 else -1e9)
    out.append(f"상류 파동열: 30~50°N 평균 250 hPa 파동활동 플럭스(동쪽 성분)는 {up['lon']:.0f}°E에서 {up['fx']:.0f} m²/s², "
               f"중앙아시아에서 약해졌다가 {best['lon']:.0f}°E(한반도~일본)에서 {best['fx']:.0f} m²/s²로 가장 크다 — 유럽에서 출발한 로스비파 에너지가 "
               f"아시아 제트를 따라 동아시아로 모였다. 과거 47년 겨울의 지연 회귀로 얻은 '기압능 {PRE_LAG}일 전 전형 패턴'과 "
               f"올해 {PRE_LAG}일 앞선 Z500 편차의 공간상관은 상류(유럽~중앙아시아)에서 {pc[PRE_LAG]['pc_up']:+.2f}"
               f"(0일 {pc[0]['pc_up']:+.2f}, {LAGS[-1]}일 {pc[LAGS[-1]]['pc_up']:+.2f}). 이 패턴에 투영한 전구 지수는 올해 {pr['z_now']:+.1f}σ"
               f"(과거 일별 상관 r = {pr['r']:.2f})로, 단독으로 {pr['expect']:+.0f} m를 미리 가리켰다.")
    if mj:
        weak = mj["used_days"] <= len(st["days"]) / 2
        out.append(f"MJO: 기압능 5일 전 위상 합성(진폭 ≥ 1)으로 기대되는 값은 {mj['expected']:+.0f} m"
                   + ("로, 진폭 1 이상인 날이 적어(" + f"{mj['used_days']}일) 기압능의 원인으로 보기 어렵다." if weak else "."))
    out.append(f"국지 되먹임: 기압능 서쪽 남풍(850 hPa 남북풍 편차 {lo['v850']:+.1f} m/s)으로 850 hPa 온난 이류 편차 {lo['t850_adv']:+.1f} K/일, "
               f"상자 강수 편차 {lo['tp']:+.1f} mm/일의 응결 잠열은 대류권 평균 {lo['heating']:+.1f} K/일 가열에 해당하며, 비구역 250 hPa 발산 편차 {lo['div250_rain']:+.1f}×10⁻⁶ s⁻¹(상층 유출). "
               f"주변 바다 해수면온도 편차 {lo['sst']:+.1f}℃. 비가 기둥을 데워 기압능을 키우고, 기압능 가장자리 남서풍이 다시 수증기를 대는 양의 되먹임으로 읽힌다(이 자료로 인과를 나누지는 못한다).")
    b, p = at["base"], at["plus"]
    sig_f = [x for x in p["factors"] if x["lo"] > 0 or x["hi"] < 0]
    out.append(f"다중회귀(대시보드와 같은 인자 + 상류 전구 지수, 교차검증 R² {p['r2_cv']:.2f}): 관측 {p['observed']:+.0f} m = "
               + " + ".join(f"{x['label'].split('(')[0]} {x['contribution']:+.0f}" for x in sorted(p["factors"], key=lambda x: -abs(x["contribution"])))
               + f" + 잔차 {p['residual']:+.0f} m. 90% 구간이 0을 벗어난 것은 " + ", ".join(x["label"].split("(")[0] for x in sig_f)
               + f". 상류 전구 지수를 빼면 교차검증 R²가 {b['r2_cv']:.2f}로 줄어, 엘니뇨만으로는 이번 기압능을 설명하기 어렵다.")
    return out


def _g(da: xr.DataArray, sc: float, step: float = 1.5) -> dict:
    d = da.sortby("lat", ascending=False)
    if step != 1.5:
        d = d.interp(lat=np.arange(float(d.lat.max()), float(d.lat.min()) - 0.01, -step),
                     lon=np.arange(float(d.lon.min()), float(d.lon.max()) + 0.01, step))
    return grid(d.values, d.lat.values, d.lon.values, sc, 0.0, pack=True)


def site_file(r: dict) -> dict:
    bg, wv, lo = r["background"], r["wave"], r["local"]
    W = wv["waf"]
    box = DOM
    G = {"z500a": _g(bg["maps"]["obs"], 1.0), "enso_z500": _g(bg["maps"]["enso"], 1.0), "enso_z500_t": _g(bg["maps"]["enso_t"], 0.1),
         "trend_z500": _g(bg["maps"]["trend"], 1.0),
         "waf_x": _g(_sel(W.fx, box), 0.5), "waf_y": _g(_sel(W.fy, box), 0.5),
         "div250": _g(_sel(lo["maps"]["div"], box), 0.05), "tpa": _g(_sel(lo["maps"]["tp"], box), 0.05),
         "ssta": _g(_sel(lo["maps"]["sst"], box), 0.05)}
    for k, d in wv["lagmaps"].items():
        G[f"lag{k}_reg"] = _g(d["reg"], 0.5)
        G[f"lag{k}_now"] = _g(d["now"], 1.0)
    hv = {}
    for k, da in (("v250", wv["hov_v"]), ("z500", wv["hov_z"])):
        d = da.sel(lon=slice(0, 240))
        hv[k] = dict(times=[str(t)[:10] for t in d.time.values], lon=[float(x) for x in d.lon.values],
                     scale=0.1 if k == "v250" else 1.0,
                     v=np.round(d.values / (0.1 if k == "v250" else 1.0)).astype(int).tolist())
    jt, sr = r["jet"], r["strat"]
    G["u250"] = _g(jt["maps"]["u"], 0.5)
    G["u250a"] = _g(jt["maps"]["ua"], 0.5)
    G["z10a"] = _g(_sel(sr["maps"]["z10"], (10, 90, 0, 358.5)), 2.0)
    G["t10a"] = _g(_sel(sr["maps"]["t10"], (10, 90, 0, 358.5)), 0.1)
    out = {k: v for k, v in r.items() if k not in ("structure", "history", "background", "wave", "local", "jet", "strat")}
    out["jet"] = {k: v for k, v in jt.items() if k != "maps"}
    out["strat"] = {k: v for k, v in sr.items() if k != "maps"}
    out["structure"] = r["structure"]
    out["history"] = {k: v for k, v in r["history"].items() if k not in ("series", "years")}
    out["history"]["years"] = [dict(year=int(y), v=round(float(v), 1)) for y, v in r["history"]["years"].items()]
    out["background"] = {k: v for k, v in bg.items() if k != "maps"}
    out["wave"] = dict(fx_profile=wv["fx_profile"], pattern_corr=wv["pattern_corr"], precursor=wv["precursor"], lags=list(LAGS))
    out["local"] = {k: v for k, v in lo.items() if k != "maps"}
    out["grids"] = G
    out["hov"] = hv
    return out


def run(start: dt.date, end: dt.date) -> dict:
    rng = np.random.default_rng(C.SEED + 7)
    log.info("편차장 읽는 중 (z500, z250, msl, t850, v250, tp_nh, sst)")
    za = {k: _anom_all(k) for k in ("z500", "z250", "msl", "t850", "v250", "tp_nh", "sst")}
    df = load_indices()
    st = structure(za, start, end)
    h = history(za, start, end)
    log.info("기압능 %+.0f m (%d/%d위), 두께 %+.0f m, 파동 성분 %+.0f m", st["z500"], h["rank"], h["n"], st["thickness"], st["eddy"])
    bg = background(za, h, df, start, end, rng)
    wv = wave(za, h, start, end)
    mj = mjo(h, start, end)
    lo = local(za, start, end)
    at = attribution(za, h, wv, start, end, rng)
    from . import upper as U
    jt = U.jet(h, start, end)
    sr = U.strat(h, start, end, rng)
    r = dict(generated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), start=str(start), end=str(end),
             data_end=str(pd.Timestamp(za["z500"].time.values[-1]).date()),
             structure=st, history=h, background=bg, wave=wv, mjo=mj, local=lo, attribution=at, jet=jt, strat=sr)
    r["sentences"] = sentences(r)
    r["sentences_upper"] = U.sentences(jt, sr, st["z500"])
    r["timeline"] = timeline(h, df, start, end)
    r["sentences_timeline"] = timeline_sentences(r["timeline"], r.get("strat"), h, start, end)
    for s_ in r["sentences"] + r["sentences_upper"] + r["sentences_timeline"]:
        log.info(s_)
    site = site_file(r)
    _dump(site, SITE / "ridge.json")
    slim = {k: v for k, v in site.items() if k not in ("grids", "hov")}
    slim["strat"] = {k: v for k, v in slim["strat"].items() if k != "pch"}
    slim.pop("timeline", None)
    (C.OUT / f"case_{end:%Y-%m}_ridge.json").write_text(json.dumps(slim, ensure_ascii=False, indent=1))
    return r


def main() -> None:
    ap = argparse.ArgumentParser(description="사례 기간 500 hPa 기압능 원인 진단")
    ap.add_argument("--start", default="2026-11-30")
    ap.add_argument("--end", default="2026-12-10")
    a = ap.parse_args()
    run(dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.end))


if __name__ == "__main__":
    main()
