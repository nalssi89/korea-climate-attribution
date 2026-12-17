"""사례 기간 상층 제트와 성층권 진단 (ridge.py에서 부른다).

제트 (250 hPa 동서풍, ERA5 일별 1.5°)
- 동아시아(120~145°E) 제트 축 위도와 중심 풍속: 기간 평균 vs 같은 날짜 평년, 1979년 이후 순위
- 기압능 북쪽(45~55°N)과 남쪽(25~35°N)의 동서풍 편차: 기압능이 제트를 남북으로 가르는지
- 해마다 같은 날짜 창에서 기압능 지수와 제트 축 위도·풍속의 상관
성층권
- 자료에서 탐지한 주요 SSW(10 hPa 60°N 동서평균풍의 동풍 전환, Charlton & Polvani 2007) 이후 경과일
- 극관(65~90°N) 고도 표준화 편차의 시간-고도 단면: 성층권 편차가 대류권으로 내려왔는지
- 과거 SSW 뒤 같은 경과일 구간의 한반도·일본 기압능 지수 합성(부트스트랩)과 같은 계절 아무 날과 비교
- 기압능 상자 위의 연직 구조(1000·500·250·10 hPa 고도, 850·100·10 hPa 기온 편차)
- 해마다 같은 날짜 창: 기압능 지수와 앞선 극소용돌이 세기(u1060, 0~30일 앞)의 상관
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd
import xarray as xr

from .. import config as C
from ..common import _doy366, field_clim, get_logger, open_field

log = get_logger("episode.upper")
JET_LON = (120.0, 145.0)
N_BOOT = 2000


def _sel(da, box):
    s, n, w, e = box
    return da.sel(lat=slice(s, n), lon=slice(w, e))


def _wmean(da, box):
    sub = _sel(da, box)
    return sub.weighted(np.cos(np.deg2rad(sub.lat))).mean(("lat", "lon"))


def _year_windows(s: pd.Series, start: dt.date, end: dt.date, shift: int = 0) -> pd.Series:
    out = {}
    for y in range(C.START_YEAR, end.year + 1):
        a = pd.Timestamp(dt.date(y, start.month, start.day)) - pd.Timedelta(days=shift)
        b = pd.Timestamp(dt.date(y, end.month, end.day)) - pd.Timedelta(days=shift)
        if start.year != end.year:          # 해를 넘는 창
            b = pd.Timestamp(dt.date(y + 1, end.month, end.day)) - pd.Timedelta(days=shift)
        seg = s[a:b]
        if len(seg) == (b - a).days + 1 and seg.notna().all():
            out[y] = float(seg.mean())
    return pd.Series(out)


def _rank(v: pd.Series, now: float, high: bool = True) -> int:
    return int(((v > now) if high else (v < now)).sum() + 1)


# ------------------------------------------------------------------ 제트
def jet(hist: dict, start: dt.date, end: dt.date) -> dict:
    u = open_field("u250").sel(lat=slice(15, 70), lon=slice(90, 180)).load()
    cl = field_clim("u250").sel(lat=slice(15, 70), lon=slice(90, 180))
    doy = xr.DataArray(_doy366(u.time), dims="time")
    ua = (u - cl.sel(doy=doy).drop_vars("doy"))
    win = slice(str(start), str(end))
    now = u.sel(time=win).mean("time")
    doys = _doy366(pd.date_range(start, end))
    clw = cl.sel(doy=doys).mean("doy")
    band = now.sel(lon=slice(*JET_LON)).mean("lon")
    bclim = clw.sel(lon=slice(*JET_LON)).mean("lon")

    def axis(prof):        # 동서풍 최대 위도(포물선 보간)와 최대 풍속
        p = prof.sel(lat=slice(20, 65))
        i = int(np.argmax(p.values))
        lat = p.lat.values
        if 0 < i < len(lat) - 1:
            y0, y1, y2 = p.values[i - 1:i + 2]
            d = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2) if (y0 - 2 * y1 + y2) != 0 else 0.0
            return float(lat[i] + d * (lat[1] - lat[0])), float(p.max())
        return float(lat[i]), float(p.max())
    def centroid(prof):    # 30 m/s 넘는 바람의 풍속 가중 평균 위도: 최대 위도보다 안정적이다(제트가 넓게 퍼지거나 둘로 갈릴 때)
        p = prof.sel(lat=slice(20, 65))
        w = np.clip(p.values - 30.0, 0, None)
        return float((p.lat.values * w).sum() / w.sum()) if w.sum() > 0 else np.nan
    ax_now, sp_now = axis(band)
    ax_cl, sp_cl = axis(bclim)
    ce_now, ce_cl = centroid(band), centroid(bclim)
    # 해마다 같은 날짜 창: 제트 축 위도·풍속, 북쪽·남쪽 동서풍 편차
    daily_band = u.sel(lon=slice(*JET_LON)).mean("lon")
    years_ax, years_sp, years_ce = {}, {}, {}
    for y in range(C.START_YEAR, end.year + 1):
        seg = daily_band.sel(time=slice(str(dt.date(y, start.month, start.day)), str(dt.date(y, end.month, end.day))))
        if seg.sizes["time"] == (end - start).days + 1:
            m_ = seg.mean("time")
            a_, s_ = axis(m_)
            years_ax[y], years_sp[y], years_ce[y] = a_, s_, centroid(m_)
    ya, ys, yc = pd.Series(years_ax), pd.Series(years_sp), pd.Series(years_ce)
    nb = _wmean(ua, (45, 55, *JET_LON)).to_series()
    sb = _wmean(ua, (25, 35, *JET_LON)).to_series()
    ynb, ysb = _year_windows(nb, start, end), _year_windows(sb, start, end)
    ri = hist["years"]
    past = [y for y in ri.index if y != end.year and y in ya.index]

    def r(a, b):
        return round(float(np.corrcoef(a.loc[past], b.loc[past])[0, 1]), 3)
    # 날마다의 제트 축(경도별 최대 위도)과 풍속: 지도에 축선으로 그린다
    lons = now.lon.values
    axis_now = [dict(lon=float(lo), lat=round(axis(now.sel(lon=lo))[0], 1), u=round(axis(now.sel(lon=lo))[1], 1)) for lo in lons[::2]]
    axis_cl = [dict(lon=float(lo), lat=round(axis(clw.sel(lon=lo))[0], 1), u=round(axis(clw.sel(lon=lo))[1], 1)) for lo in lons[::2]]
    prof = [dict(lat=float(la), now=round(float(band.sel(lat=la)), 1), clim=round(float(bclim.sel(lat=la)), 1))
            for la in band.sel(lat=slice(15, 70)).lat.values]
    return dict(
        axis_lat=round(ax_now, 1), axis_lat_clim=round(ax_cl, 1), axis_shift=round(ax_now - ax_cl, 1),
        axis_rank_north=_rank(ya.drop(end.year, errors="ignore"), ax_now),
        centroid=round(ce_now, 1), centroid_clim=round(ce_cl, 1), centroid_shift=round(ce_now - ce_cl, 1),
        centroid_rank_north=_rank(yc.drop(end.year, errors="ignore"), ce_now), r_ridge_centroid=r(ri, yc), core=round(sp_now, 1), core_clim=round(sp_cl, 1),
        core_rank=_rank(ys.drop(end.year, errors="ignore"), sp_now), n=int(len(ya)),
        north=round(float(ynb.loc[end.year]), 1), north_rank=_rank(ynb.drop(end.year), float(ynb.loc[end.year])),
        south=round(float(ysb.loc[end.year]), 1), south_rank_low=_rank(ysb.drop(end.year), float(ysb.loc[end.year]), high=False),
        r_ridge_axis=r(ri, ya), r_ridge_core=r(ri, ys), r_ridge_north=r(ri, ynb), r_ridge_south=r(ri, ysb),
        profile=prof, axis_now=axis_now, axis_clim=axis_cl,
        maps=dict(u=now, ua=now - clw.drop_vars("doy", errors="ignore")))


# ------------------------------------------------------------------ 성층권
def strat(hist: dict, start: dt.date, end: dt.date, rng) -> dict:
    case = json.loads((C.OUT / "ssw_case.json").read_text()) if (C.OUT / "ssw_case.json").exists() else {}
    ev = pd.read_csv(C.OUT / "events_ssw.csv", parse_dates=["date"])
    onset = pd.Timestamp(case["onset"]) if case.get("onset") else None
    out = dict(onset=str(onset.date()) if onset is not None else None, kind=case.get("kind"),
               vortex=case.get("detail", {}).get("vortex", {}).get("kind"), u_min=case.get("u_min"))
    # 극관 고도 표준화 편차 시간-고도 단면 (10~1000 hPa)
    from ..indices.strat import pch_std_anom
    with xr.open_dataset(C.DATA / "merged" / "strat.nc") as d:
        st = d.load()
    pch = pch_std_anom(st.pcap)
    t0 = pd.Timestamp(start) - pd.Timedelta(days=60)
    sec = pch.sel(time=slice(str(t0.date()), str(end)))
    out["pch"] = dict(levels=[int(x) for x in sec.level.values], dates=[str(t)[:10] for t in sec.time.values],
                      v=np.round(sec.transpose("level", "time").values, 2).tolist())
    win = slice(str(start), str(end))
    out["pch_window"] = {int(lv): round(float(pch.sel(level=lv, time=win).mean()), 2) for lv in (10, 100, 500, 1000)}
    u = st.u1060.to_series()
    ucl = u.groupby(_doy366(u.index)).mean()
    out["u1060_window"] = round(float(u[str(start):str(end)].mean()), 1)
    out["u1060_clim"] = round(float(ucl.loc[_doy366(pd.date_range(start, end))].mean()), 1)
    s = hist["series"]
    if onset is not None:
        l0, l1 = (pd.Timestamp(start) - onset).days, (pd.Timestamp(end) - onset).days
        out["lag"] = [l0, l1]
        # 과거 SSW(올해 사건 제외) 뒤 같은 경과일 평균 기압능 지수
        vals = []
        for t in ev.date:
            if abs((t - onset).days) < 60:      # 올해 사건은 뺀다
                continue
            seg = s[t + pd.Timedelta(days=l0):t + pd.Timedelta(days=l1)]
            if len(seg) == l1 - l0 + 1:
                vals.append(float(seg.mean()))
        vals = np.array(vals)
        boot = np.array([rng.choice(vals, len(vals)).mean() for _ in range(N_BOOT)])
        # 같은 계절(11~3월) 아무 날 시작의 같은 길이 창 평균 분포
        idx = s.index[(s.index.month.isin([11, 12, 1, 2, 3])) & (s.index.year < end.year)]
        pool = np.array([s[t:t + pd.Timedelta(days=l1 - l0)].mean() for t in rng.choice(idx, 3000)])
        null = np.array([rng.choice(pool, len(vals)).mean() for _ in range(N_BOOT)])
        out["composite"] = dict(n=int(len(vals)), mean=round(float(vals.mean()), 1), ci=[round(float(np.percentile(boot, 5)), 1), round(float(np.percentile(boot, 95)), 1)],
                                frac_pos=round(float((vals > 0).mean()), 2), p_higher=round(float((null >= vals.mean()).mean()), 3),
                                now=round(float(s[win].mean()), 1), values=[round(float(v), 1) for v in vals])
    # 해마다 같은 날짜 창: 기압능 지수 vs k일 앞선 극소용돌이(u1060 편차)
    ua = u - ucl.reindex(_doy366(u.index)).values
    ri = hist["years"].drop(end.year)
    lagr = []
    for k in (0, 5, 10, 15, 20, 25, 30):
        uy = _year_windows(ua, start, end, shift=k)
        common = ri.index.intersection(uy.index)
        lagr.append(dict(lag=k, r=round(float(np.corrcoef(ri.loc[common], uy.loc[common])[0, 1]), 3), now=round(float(uy.loc[end.year]), 1)))
    out["u_lag_corr"] = lagr
    # 기압능 상자 위 연직 구조
    from .ridge import RIDGE
    prof = {}
    for name, key in (("z500", "Z500"), ("z250", "Z250"), ("z10", "Z10"), ("t850", "T850"), ("t100", "T100"), ("t10", "T10")):
        da = open_field(name).sel(time=win).load().mean("time")
        clw = field_clim(name).sel(doy=_doy366(pd.date_range(start, end))).mean("doy")
        prof[key] = round(float(_wmean(da - clw, RIDGE)), 1)
    ms = open_field("msl").sel(time=win).load().mean("time") - field_clim("msl").sel(doy=_doy366(pd.date_range(start, end))).mean("doy")
    prof["Z1000"] = round(float(_wmean(ms, RIDGE)) * 100 / (1.27 * C.G), 1)
    out["column"] = prof
    # 북반구 10 hPa 고도·기온 편차 지도 (기간 평균)
    maps = {}
    for name in ("z10", "t10"):
        da = open_field(name).sel(time=win).load().mean("time")
        clw = field_clim(name).sel(doy=_doy366(pd.date_range(start, end))).mean("doy")
        maps[name] = (da - clw.drop_vars("doy", errors="ignore"))
    out["maps"] = maps
    return out


# ------------------------------------------------------------------ 문장
def sentences(j: dict, s: dict, z500: float) -> list[str]:
    out = []
    lat_word = "북쪽" if j["centroid_shift"] > 0 else "남쪽"
    strong = max(abs(j["r_ridge_north"]), abs(j["r_ridge_south"]))
    out.append(f"제트: 120~145°E 평균 250 hPa 제트(30 m/s 넘는 바람의 풍속 가중 위도)는 {j['centroid']:.1f}°N로 평년({j['centroid_clim']:.1f}°N)보다 "
               f"{abs(j['centroid_shift']):.1f}° {lat_word}({j['n']}개 해 중 북쪽 순 {j['centroid_rank_north']}위), 최대 풍속 {j['core']:.0f} m/s(평년 {j['core_clim']:.0f}, 강한 순 {j['core_rank']}위). "
               f"기압능 북쪽(45~55°N) 동서풍 편차 {j['north']:+.1f} m/s(강한 순 {j['north_rank']}위), 남쪽(25~35°N) {j['south']:+.1f} m/s(약한 순 {j['south_rank_low']}위): "
               + ("평소 30°N 부근에 있던 아열대 제트가 약해지고 기압능 북쪽 가장자리를 따라 바람이 강해져, 제트가 기압능을 북쪽으로 돌아 흘렀다. "
                  if j["north"] > 0 and j["south"] < 0 else "")
               + f"해마다 같은 날짜 창에서 기압능 지수와 북쪽 동서풍의 상관 r = {j['r_ridge_north']:+.2f}, 남쪽과 {j['r_ridge_south']:+.2f}, 제트 위도와 {j['r_ridge_centroid']:+.2f}로 "
               + ("제트의 북상·약화는 기압능과 늘 함께 나타나는 같은 현상의 다른 얼굴이다(어느 쪽이 원인인지 이 상관으로는 가리지 못한다)." if strong >= 0.5
                  else "제트와 기압능의 연관은 약하다."))
    if s.get("onset"):
        c = s.get("composite", {})
        out.append(f"성층권: 자료에서 탐지한 주요 SSW가 {s['onset']}({s['vortex'] or ''}, 10 hPa 60°N 동서풍 최저 {s['u_min']:+.1f} m/s)에 일어나 분석 기간은 발생 {s['lag'][0]}~{s['lag'][1]}일 뒤다. "
                   f"기간 평균 10 hPa 60°N 동서풍 {s['u1060_window']:.0f} m/s(평년 {s['u1060_clim']:.0f}), 극관 고도 표준화 편차는 10 hPa {s['pch_window'][10]:+.1f}σ, "
                   f"100 hPa {s['pch_window'][100]:+.1f}σ, 500 hPa {s['pch_window'][500]:+.1f}σ, 1000 hPa {s['pch_window'][1000]:+.1f}σ.")
        if c:
            sig = c["ci"][0] > 0
            out.append(f"과거 SSW {c['n']}건 뒤 같은 경과일({s['lag'][0]}~{s['lag'][1]}일)의 한반도·일본 500 hPa 편차는 평균 {c['mean']:+.0f} m(90% {c['ci'][0]:+.0f}~{c['ci'][1]:+.0f}, "
                       f"양수 비율 {100 * c['frac_pos']:.0f}%), 같은 계절 아무 날보다 높을 확률 p = {c['p_higher']:.2f}. 올해 {z500:+.0f} m는 "
                       + (f"SSW 뒤 기압능이 다소 강해지는 경향과 같은 방향이지만 과거 평균의 약 {z500 / c['mean']:.0f}배로, SSW는 배경 정도의 몫이다." if sig else
                          "과거 SSW 합성으로는 설명되지 않는다: SSW 뒤 한반도·일본 상층에 기압능이 생긴다는 일관된 신호가 없다."))
        lr = max(s["u_lag_corr"], key=lambda x: abs(x["r"]))
        out.append(f"해마다 같은 날짜 창에서 기압능 지수와 앞선 극소용돌이 세기(10 hPa 60°N 동서풍 편차)의 상관은 최대 r = {lr['r']:+.2f}({lr['lag']}일 앞)로 "
                   + ("약하다" if abs(lr["r"]) < 0.3 else "의미가 있다") + f". 올해 그 값은 {lr['now']:+.1f} m/s.")
    col = s["column"]
    out.append(f"기압능 상자 위 연직 구조: 고도 편차 1000 hPa {col['Z1000']:+.0f} m, 500 hPa {z500:+.0f} m, 250 hPa {col['Z250']:+.0f} m, 10 hPa {col['Z10']:+.0f} m; "
               f"기온 편차 850 hPa {col['T850']:+.1f}℃, 100 hPa {col['T100']:+.1f}℃, 10 hPa {col['T10']:+.1f}℃. "
               + ("대류권이 따뜻하고 대류권계면 부근(100 hPa)이 차가운 전형적 상층 기압능(대류권계면이 높아진 구조)이다." if col["T850"] > 0 and col["T100"] < 0 else
                  "대류권과 하부 성층권이 함께 따뜻하다."))
    return out
