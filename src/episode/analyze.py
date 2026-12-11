"""사례 진단과 기후인자 기여도.

1. 관측(ASOS 62개 지점): 사례 기간 전국 강수·기온과 1979년 이후 같은 날짜 순위
2. 6시간 장(ERA5 → IFS 분석장): 한반도 수증기 수송, 가강수량, 기압계 지수, 상층 기압골, 강수
3. 우박 환경: 우박 보고 시각·지역의 불안정(MUCAPE, 500 hPa 기온, 700~500 hPa 기온감률, TT 지수, 0°C 고도, 연직 시어)
4. 기후인자: 1979~2025년 같은 날짜 창의 전국 강수와 11월 인자(엔소·극소용돌이·우랄·해빙·한반도 주변 SST) 다중회귀,
   부트스트랩 구간과 이번 해 기여분. 엘니뇨 회귀 패턴(해면기압·850 hPa 바람·강수)과 관측 패턴의 공간상관.
"""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd
import xarray as xr

from .. import config as C
from ..common import _doy366, get_logger, load_indices, open_field, series_clim
from . import HOURS, LAT, LON
from . import clim as CL

log = get_logger("episode.analyze")
ROOT = C.DATA / "episode"

KOREA = (33.0, 38.5, 124.5, 130.0)        # 한반도·주변 바다 (남, 북, 서, 동) — 수증기 수송·가강수량 상자
KOREA_LAND = (34.5, 38.0, 126.0, 129.5)   # 남한 내륙
HAIL_BOX = {"honam": ("호남(함평·무안·광주·임실)", (34.6, 35.9, 126.0, 127.6)),
            "jeju": ("제주 서귀포", (33.0, 33.6, 126.1, 127.0))}
FACTORS = {   # 11월 평균 인자 (미리 정한 목록: 파이프라인 회귀 인자 + 한반도 주변 해역 SST)
    "trend": "장기 추세", "nino34": "엔소(Niño3.4)", "pv": "성층권 극소용돌이(U10 60°N)", "ural": "우랄 Z500",
    "bk_ice": "바렌츠-카라 해빙", "kor_sea_sst": "한반도 주변 해역 SST",
}
N_BOOT = 2000
RIDGE = (30.0, 45.0, 120.0, 145.0)    # 한반도·일본 상층 기압능 상자
TROUGH = (45.0, 60.0, 90.0, 115.0)    # 몽골·바이칼 상층 기압골 상자


# ------------------------------------------------------------------ 자료 묶기
def load_fields(start: dt.datetime, end: dt.datetime) -> xr.Dataset:
    """ERA5(있는 날)와 IFS(그 뒤)를 6시간 간격으로 이어 붙인다. 좌표 src에 출처를 적는다."""
    era = sorted((ROOT / "era5").glob("*.nc"))
    parts, tp1 = [], []
    for f in era:
        with xr.open_dataset(f) as d:
            d = d.load()
        tp1.append(d["tp1h"])
        parts.append(d.drop_vars(["tp1h", "sst", "time1h"]).assign(sst=d["sst"].expand_dims(time=d.time.values)))
    e = xr.concat(parts, "time")
    hr = xr.concat(tp1, "time1h").rename(time1h="time")
    tp6 = hr.rolling(time=6).sum().sel(time=e.time)          # 앞 5시각 + 그 시각 = (T-6h, T] 누적
    e["tp6"] = tp6
    e = e.assign_coords(src=("time", ["ERA5"] * e.sizes["time"]))
    last_era = pd.Timestamp(e.time.values[-1])
    ifs = []
    for f in sorted((ROOT / "ifs").glob("20*.nc")):
        t = pd.Timestamp(dt.datetime.strptime(f.stem, "%Y%m%d%H"))
        if t > last_era:
            with xr.open_dataset(f) as d:
                ifs.append(d.load())
    if ifs:
        i = xr.concat(ifs, "time")
        i["sst"] = e["sst"].isel(time=-1, drop=True).expand_dims(time=i.time.values)   # IFS 공개 자료에는 SST가 없다: ERA5 마지막 값 유지
        i = i.assign_coords(src=("time", ["IFS"] * i.sizes["time"]))
        e = xr.concat([e, i], "time")
    return e.sel(time=slice(start, end))


def box_mean(da: xr.DataArray, box, land: xr.DataArray | None = None) -> xr.DataArray:
    s, n, w, e_ = box
    sub = da.sel(lat=slice(n, s), lon=slice(w, e_))
    wgt = np.cos(np.deg2rad(sub.lat))
    if land is not None:
        wgt = wgt * land.sel(lat=slice(n, s), lon=slice(w, e_))
    return sub.weighted(wgt.fillna(0)).mean(("lat", "lon"))


def anomalies(ds: xr.Dataset) -> xr.Dataset:
    """파이프라인 평년(1.5° 일평균) 대비 편차. 6시간 값을 일평균 평년과 비교한다(일변화가 큰 2 m 기온은 주의)."""
    t = ds.time.values
    doy = xr.DataArray(_doy366(pd.DatetimeIndex(t)), dims="time")
    out = xr.Dataset()
    for v in ("msl", "z500", "t850", "u850", "v850", "q850", "u250", "t2m", "sst"):
        cl = CL.pipe_clim(v, t).sel(doy=doy).drop_vars("doy")
        out[v] = ds[v] - cl.values
    cl = CL.pipe_clim("tp", t).sel(doy=doy).drop_vars("doy")
    out["tp6"] = ds["tp6"] - cl.values / 4.0
    return out


# ------------------------------------------------------------------ 관측
def kma_national(ep: pd.DataFrame) -> pd.DataFrame:
    """1979년~ 전국(62개 지점) 일평균 기온·강수(파이프라인 연 단위 파일) + 사례 기간 자료(이 모듈이 받은 일자료)."""
    from .. import kma_official as K
    from ..fetch import kma
    hist = kma.national_daily()
    sub = ep[ep.stn.isin(K.REPRESENTATIVE_IDS)].groupby("date")
    cur = pd.DataFrame({"ta": sub.ta.mean(), "rn": sub.rn.mean(), "n": sub.stn.count()})
    cur = cur[cur.n >= 56]
    df = hist[["ta", "rn", "ta_norm", "rn_norm"]].copy()
    df = df.reindex(df.index.union(cur.index))
    df.loc[cur.index, "ta"] = cur.ta
    df.loc[cur.index, "rn"] = cur.rn
    # 평년(1991~2020)은 통합 지점 기준 값으로, 조화 평활한 일별 평년
    df["ta_clim"] = series_clim(df["ta_norm"].fillna(df["ta"]))
    df["rn_clim"] = series_clim(df["rn_norm"].fillna(df["rn"]))
    return df


def window_rank(s: pd.Series, start: dt.date, end: dt.date, how: str) -> pd.Series:
    """같은 달·일 창(start~end)의 해별 합 또는 평균."""
    vals = {}
    for y in range(C.START_YEAR, start.year + 1):
        a, b = dt.date(y, start.month, start.day), dt.date(y, end.month, end.day)
        w = s[str(a):str(b)]
        if w.notna().sum() == (b - a).days + 1:
            vals[y] = w.sum() if how == "sum" else w.mean()
    return pd.Series(vals)


def obs_summary(nat: pd.DataFrame, ep: pd.DataFrame, start: dt.date, end: dt.date) -> dict:
    from .. import kma_official as K
    w = nat[str(start):str(end)]
    rn_y = window_rank(nat.rn, start, end, "sum")
    ta_y = window_rank(nat.ta - nat.ta_clim, start, end, "mean")
    wet = ep[ep.stn.isin(K.REPRESENTATIVE_IDS)].assign(wet=lambda d: d.rn >= 0.1).groupby("date").wet.mean()
    days = []
    for d, r in w.iterrows():
        days.append(dict(date=str(d.date()), rn=round(float(r.rn), 1), rn_clim=round(float(r.rn_clim), 2),
                         ta=round(float(r.ta), 1), ta_anom=round(float(r.ta - r.ta_clim), 1),
                         wet_frac=round(float(wet.get(d, np.nan)), 3)))
    cur_rn, cur_ta = float(rn_y.iloc[-1]), float(ta_y.iloc[-1])
    base_rn = rn_y.loc[C.CLIM[0]:C.CLIM[1]]
    dec_normal = K.CRITERIA["precip"]["normal"][11]
    return dict(
        start=str(start), end=str(end), n_days=len(w), days=days,
        rn_total=round(cur_rn, 1), rn_normal=round(float(base_rn.mean()), 1),
        rn_ratio=round(cur_rn / float(base_rn.mean()) * 100, 0),
        rn_dec_month_normal=dec_normal, rn_vs_dec_month=round(cur_rn / dec_normal * 100, 0),
        rn_rank=int((rn_y > cur_rn).sum() + 1), n_years=int(rn_y.size), year0=int(rn_y.index[0]),
        rn_prev_max=dict(year=int(rn_y.iloc[:-1].idxmax()), value=round(float(rn_y.iloc[:-1].max()), 1)),
        wet_days=int((w.rn >= 1.0).sum()),
        ta_anom=round(cur_ta, 2), ta_rank=int((ta_y > cur_ta).sum() + 1),
        ta_sigma=round(cur_ta / float(ta_y.loc[C.CLIM[0]:C.CLIM[1]].std()), 2),
        rn_by_year={int(k): round(float(v), 1) for k, v in rn_y.items()},
        ta_by_year={int(k): round(float(v), 2) for k, v in ta_y.items()},
    )


def station_totals(ep: pd.DataFrame, stns: pd.DataFrame | None, start: dt.date, end: dt.date) -> list:
    if stns is None:
        return []
    w = ep[(ep.date >= pd.Timestamp(start)) & (ep.date <= pd.Timestamp(end))]
    g = w.groupby("stn").agg(rn=("rn", "sum"), n=("rn", "count"), ta=("ta", "mean"), r60=("rn_60m", "max"))
    g = g[g.n == (end - start).days + 1].join(stns.set_index("stn"), how="inner")
    return [dict(stn=int(i), name=r["name"], lat=round(r.lat, 3), lon=round(r.lon, 3), rn=round(float(r.rn), 1),
                 ta=round(float(r.ta), 1), r60=None if pd.isna(r.r60) else round(float(r.r60), 1))
            for i, r in g.iterrows()]


# ------------------------------------------------------------------ 6시간 장 지수
def series(ds: xr.Dataset, an: xr.Dataset, wb: xr.Dataset) -> pd.DataFrame:
    ivt_u, ivt_v = box_mean(ds.ivt_u, KOREA), box_mean(ds.ivt_v, KOREA)
    tcwv_m, tcwv_s = CL.wb2_at(wb, "tcwv", ds.time.values)
    out = pd.DataFrame({
        "src": ds.src.values,
        "ivt": np.hypot(ivt_u, ivt_v).values, "ivt_dir": (np.degrees(np.arctan2(-ivt_u, -ivt_v)) % 360).values,
        "tcwv": box_mean(ds.tcwv, KOREA).values,
        "tcwv_z": box_mean((ds.tcwv - tcwv_m.values) / tcwv_s.values, KOREA).values,
        "v850_anom": box_mean(an.v850, KOREA).values, "t850_anom": box_mean(an.t850, KOREA).values,
        "msl_korea": box_mean(ds.msl, KOREA).values,
        "phil_sea": box_mean(an.msl, C.REGIONS["phil_sea"]).values,
        "siberian_high": box_mean(an.msl, C.REGIONS["siberian_high"]).values,
        # 동고서저 지수: 일본 동쪽(30~40°N, 140~155°E) − 중국 동부(30~40°N, 110~122°E) 해면기압 편차. 양이면 한반도에 남풍 편차
        "east_west": (box_mean(an.msl, (30, 40, 140, 155)) - box_mean(an.msl, (30, 40, 110, 122))).values,
        "z500_upstream": box_mean(an.z500, (30, 42, 110, 124)).values,   # 한반도 서쪽 상층 기압골(음이면 기압골)
        "z500_ridge": box_mean(an.z500, RIDGE).values,                    # 한반도·일본 상층 기압능
        "z500_trough": box_mean(an.z500, TROUGH).values,                  # 몽골·바이칼 상층 기압골
        "tp6_korea": box_mean(ds.tp6, KOREA_LAND).values,
        "sst_korea": box_mean(an.sst, (30, 38, 120, 130)).values,
    }, index=pd.DatetimeIndex(ds.time.values))
    return out.round(3)


def hail_env(ds: xr.Dataset, wb: xr.Dataset, times: list[pd.Timestamp]) -> list:
    """우박 보고 지역의 6시간 분석장 불안정 지표와 평년 대비."""
    t5m, t5s = CL.wb2_at(wb, "t500", ds.time.values)
    lrm, lrs = CL.wb2_at(wb, "lr", ds.time.values)
    lr = CL.lapse_rate(ds.t700, ds.t500)
    # 850 hPa 이슬점(Bolton 1980), TT 지수 = T850 + Td850 − 2·T500
    q = ds.q850 / 1000.0
    e = q * 850.0 / (0.622 + 0.378 * q)
    td = 243.5 * np.log(e / 6.112) / (17.67 - np.log(e / 6.112))
    tt = ds.t850 + td - 2 * ds.t500
    shear = np.hypot(ds.u250 - ds.u850, ds.v250 - ds.v850)
    out = []
    for key, (name, box) in HAIL_BOX.items():
        for t in times:
            if t not in ds.indexes["time"]:
                continue
            sel = dict(time=t)
            row = dict(region=key, name=name, time=str(t), src=str(ds.src.sel(time=t).item()))
            sub = lambda da: da.sel(**sel).sel(lat=slice(box[1], box[0]), lon=slice(box[2], box[3]))
            row["cape_max"] = float(sub(ds.cape).max())
            row["t500"] = float(sub(ds.t500).mean())
            row["t500_z"] = float(((sub(ds.t500) - sub(t5m)) / sub(t5s)).mean())
            row["lr"] = float(sub(lr).mean())
            row["lr_z"] = float(((sub(lr) - sub(lrm)) / sub(lrs)).mean())
            row["tt"] = float(sub(tt).max())
            row["frz"] = float(sub(ds.frz).mean())
            row["shear"] = float(sub(shear).mean())
            row["tcwv"] = float(sub(ds.tcwv).mean())
            row["tp6"] = float(sub(ds.tp6).max())
            out.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()})
    return out


def upper_low(ds: xr.Dataset, an: xr.Dataset) -> list:
    """시각마다 동아시아(25~50°N, 105~140°E) 500 hPa 고도 편차 최소점(상층 기압골·절리저기압 중심)과 그곳 500 hPa 기온."""
    out = []
    sub = an.z500.sel(lat=slice(50, 25), lon=slice(105, 140))
    for t in ds.time.values:
        a = sub.sel(time=t)
        i = np.unravel_index(int(np.nanargmin(a.values)), a.shape)
        la, lo = float(a.lat[i[0]]), float(a.lon[i[1]])
        out.append(dict(time=str(pd.Timestamp(t)), lat=la, lon=lo, z500_anom=round(float(a.values[i]), 1),
                        t500=round(float(ds.t500.sel(time=t, lat=la, lon=lo)), 1)))
    return out


# ------------------------------------------------------------------ 기후인자
def _ols(X: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.linalg.lstsq(np.column_stack([np.ones(len(y)), X]), y, rcond=None)[0]


def factor_regression(nat: pd.DataFrame, start: dt.date, end: dt.date, df: pd.DataFrame, forcing: pd.DataFrame) -> dict:
    """해별 [start~end] 전국 강수(mm)를 11월 평균 인자로 회귀. 표준화 계수, 해 단위 부트스트랩 90% 구간, 이번 해 기여분."""
    rn_y = window_rank(nat.rn, start, end, "sum")
    ta_y = window_rank(nat.ta - nat.ta_clim, start, end, "mean")
    pre = {}
    for y in rn_y.index:
        a, b = f"{y}-11-01", f"{y}-11-30"
        row = {"trend": float(y)}
        for k in ("nino34", "pv", "ural", "bk_ice"):
            row[k] = df.loc[a:b, k].mean()
        row["kor_sea_sst"] = forcing.loc[a:b, "kor_sea_sst"].mean()
        pre[y] = row
    X = pd.DataFrame(pre).T[list(FACTORS)]
    res = {}
    rng = np.random.default_rng(C.SEED)
    for tgt, ys, unit in (("rn", rn_y, "mm"), ("ta", ta_y, "°C")):
        d = X.join(ys.rename("y")).dropna()
        cur_year = start.year
        if cur_year not in d.index:
            continue
        hist = d.drop(cur_year)
        mu, sd = hist[list(FACTORS)].mean(), hist[list(FACTORS)].std()
        Z = (d[list(FACTORS)] - mu) / sd
        Zh, yh = Z.loc[hist.index].values, hist.y.values
        beta = _ols(Zh, yh)
        boots = []
        for _ in range(N_BOOT):
            i = rng.integers(0, len(yh), len(yh))
            boots.append(_ols(Zh[i], yh[i]))
        boots = np.array(boots)
        # 한 해 빼기 교차검증 R²
        pred = np.array([np.r_[1, Zh[k]] @ _ols(np.delete(Zh, k, 0), np.delete(yh, k)) for k in range(len(yh))])
        r2cv = 1 - np.sum((yh - pred) ** 2) / np.sum((yh - yh.mean()) ** 2)
        zc = Z.loc[cur_year].values
        contrib = beta[1:] * zc
        cb = boots[:, 1:] * zc
        obs = float(d.loc[cur_year, "y"])
        mean_h = float(yh.mean())
        res[tgt] = dict(
            unit=unit, observed=round(obs, 2), clim=round(mean_h, 2), anomaly=round(obs - mean_h, 2),
            predicted=round(float(contrib.sum()), 2), residual=round(obs - mean_h - float(contrib.sum()), 2),
            r2_cv=round(float(r2cv), 3), n_years=int(len(yh)),
            factors=[dict(key=k, label=FACTORS[k], z=round(float(zc[j]), 2), x=round(float(d.loc[cur_year, k]), 3),
                          beta=round(float(beta[j + 1]), 3), contribution=round(float(contrib[j]), 2),
                          lo=round(float(np.percentile(cb[:, j], 5)), 2), hi=round(float(np.percentile(cb[:, j], 95)), 2),
                          r=round(float(np.corrcoef(hist[k], yh)[0, 1]), 3))
                     for j, k in enumerate(FACTORS)])
    # 엘니뇨 해 합성: 11월 Niño3.4 ≥ 1.0°C
    d = X.join(rn_y.rename("rn")).join(ta_y.rename("ta"))
    hist = d.drop(start.year, errors="ignore")
    en = hist[hist.nino34 >= 1.0]
    ln = hist[hist.nino34 <= -1.0]
    nu = hist[(hist.nino34 > -1.0) & (hist.nino34 < 1.0)]
    boot = [rng.choice(hist.rn.values, len(en)).mean() for _ in range(N_BOOT)]
    res["enso_composite"] = dict(
        threshold=1.0, el_nino_years=[int(y) for y in en.index], la_nina_years=[int(y) for y in ln.index],
        rn_el_nino=round(float(en.rn.mean()), 1), rn_la_nina=round(float(ln.rn.mean()), 1),
        rn_neutral=round(float(nu.rn.mean()), 1), rn_all=round(float(hist.rn.mean()), 1),
        ta_el_nino=round(float(en.ta.mean()), 2), ta_neutral=round(float(nu.ta.mean()), 2),
        p_el_nino_wetter=round(float(np.mean(np.array(boot) >= en.rn.mean())), 3),
        nino34_now=round(float(d.loc[start.year, "nino34"]), 2) if start.year in d.index else None,
        nino34_rank=int((hist.nino34 > d.loc[start.year, "nino34"]).sum() + 1) if start.year in d.index else None,
        r_nino_rn=round(float(np.corrcoef(hist.nino34, hist.rn)[0, 1]), 3),
        years=[dict(year=int(y), nino34=round(float(r.nino34), 2), rn=round(float(r.rn), 1)) for y, r in d.iterrows()],
    )
    return res


def concurrent_links(df: pd.DataFrame, nat: pd.DataFrame, ser: pd.DataFrame, start: dt.date, end: dt.date) -> dict:
    """같은 창의 순환 지수(필리핀해 고기압, 시베리아 고기압)와 전국 강수, 그리고 11월 Niño3.4 → 필리핀해 고기압 연결."""
    rn_y = window_rank(nat.rn, start, end, "sum")
    rows = {}
    for y in rn_y.index:
        a, b = dt.date(y, start.month, start.day), dt.date(y, end.month, end.day)
        rows[y] = dict(phil_sea=df.loc[str(a):str(b), "phil_sea"].mean(),
                       siberian_high=df.loc[str(a):str(b), "siberian_high"].mean(),
                       nino34=df.loc[f"{y}-11-01":f"{y}-11-30", "nino34"].mean(), rn=rn_y[y])
    d = pd.DataFrame(rows).T
    cur = start.year
    s = ser[str(start):str(end) + " 23:59"]
    d.loc[cur, "phil_sea"] = float(s.phil_sea.mean())          # 이번 해는 사례 자료(0.5°)로 같은 정의
    d.loc[cur, "siberian_high"] = float(s.siberian_high.mean())
    h = d.drop(cur).dropna()

    def r(a, b):
        return round(float(np.corrcoef(h[a], h[b])[0, 1]), 3)

    def rank(k):
        return int((h[k] > d.loc[cur, k]).sum() + 1)
    return dict(r_phil_rn=r("phil_sea", "rn"), r_sib_rn=r("siberian_high", "rn"), r_nino_phil=r("nino34", "phil_sea"),
                phil_sea_now=round(float(d.loc[cur, "phil_sea"]), 2), phil_sea_rank=rank("phil_sea"),
                siberian_high_now=round(float(d.loc[cur, "siberian_high"]), 2), siberian_high_rank=rank("siberian_high"),
                n_years=int(len(h)))


def enso_patterns(df: pd.DataFrame, an_mean: xr.Dataset, start: dt.date, end: dt.date, nino_now: float) -> dict:
    """같은 창 평균 편차장(1979~2025)을 11월 Niño3.4로 회귀한 패턴 × 이번 해 Niño3.4와 관측 편차의 공간상관."""
    years = range(C.START_YEAR, start.year)
    nino = pd.Series({y: df.loc[f"{y}-11-01":f"{y}-11-30", "nino34"].mean() for y in years})
    out = {}
    dom = dict(lat=slice(55, 0), lon=slice(100, 180))
    for name, src, f in (("msl", "msl", lambda a: a), ("v850", "v850", lambda a: a), ("u850", "u850", lambda a: a),
                         ("tp", "tp_nh", lambda a: a)):
        da = open_field(src)
        sel = []
        for y in years:
            a, b = dt.date(y, start.month, start.day), dt.date(y, end.month, end.day)
            sel.append(da.sel(time=slice(str(a), str(b))).mean("time"))
        F = f(xr.concat(sel, "year").assign_coords(year=list(years))).load()
        F = F.sortby("lat", ascending=False).sel(lat=slice(60, -10), lon=slice(LON[0], LON[-1]))
        Fa = F - F.mean("year")
        x = (nino - nino.mean()).values
        slope = (Fa * xr.DataArray(x, dims="year", coords={"year": list(years)})).sum("year") / np.sum(x ** 2)
        resid = Fa - slope * xr.DataArray(x, dims="year", coords={"year": list(years)})
        se = np.sqrt((resid ** 2).sum("year") / (len(x) - 2) / np.sum(x ** 2))
        tval = slope / se
        expect = slope * nino_now                                     # 이번 해 Niño3.4로 기대되는 편차
        obs = an_mean[name].interp(lat=F.lat, lon=F.lon)
        a1, a2 = expect.sel(**dom), obs.sel(**dom)
        w = np.cos(np.deg2rad(a1.lat)) * xr.ones_like(a1)
        m = np.isfinite(a1) & np.isfinite(a2)
        a1v, a2v, wv = a1.values[m.values], a2.values[m.values], w.values[m.values]
        a1c, a2c = a1v - np.average(a1v, weights=wv), a2v - np.average(a2v, weights=wv)
        pc = float(np.sum(wv * a1c * a2c) / np.sqrt(np.sum(wv * a1c ** 2) * np.sum(wv * a2c ** 2)))
        out[name] = dict(expect=expect, obs=obs, t=tval, pattern_corr=round(pc, 3))
    return out


def validate() -> list:
    """ERA5와 IFS 분석장이 겹치는 시각(ERA5 마지막 날)의 영역 전체 비교: 상관, RMSE, 평균 차(IFS − ERA5)."""
    era = sorted((ROOT / "era5").glob("*.nc"))
    if not era:
        return []
    with xr.open_dataset(era[-1]) as d:
        e = d.load()
    rows = {}
    for t in e.time.values:
        f = ROOT / "ifs" / pd.Timestamp(t).strftime("%Y%m%d%H.nc")
        if not f.exists():
            continue
        with xr.open_dataset(f) as d:
            i = d.load().isel(time=0)
        for v in ("msl", "t2m", "tcwv", "ivt_u", "ivt_v", "z500", "t500", "t850", "q850", "v850", "u250", "frz", "cape"):
            if v not in i or v not in e:
                continue
            a, b = e[v].sel(time=t).values.ravel(), i[v].values.ravel()
            m = np.isfinite(a) & np.isfinite(b)
            rows.setdefault(v, []).append((a[m], b[m]))
    out = []
    for v, ab in rows.items():
        a = np.concatenate([x[0] for x in ab]); b = np.concatenate([x[1] for x in ab])
        out.append(dict(var=v, n_times=len(ab), r=round(float(np.corrcoef(a, b)[0, 1]), 3),
                        rmse=round(float(np.sqrt(np.mean((a - b) ** 2))), 2), bias=round(float(np.mean(b - a)), 2),
                        era5_mean=round(float(a.mean()), 2), ifs_mean=round(float(b.mean()), 2)))
    return out


def mjo_index() -> pd.DataFrame:
    """실시간 OMI(ROMI, NOAA PSL, CPC OLR 기반) 일 지수. RMM과 같은 위상 정의로 (x, y) = (PC2, −PC1)을 쓴다(Kiladis et al. 2014).
    위상 1~8: x–y 평면에서 −180°부터 45°씩."""
    f = ROOT / "mjo" / "romi.cpcolr.1x.txt"
    if not f.exists():
        import requests
        f.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get("https://psl.noaa.gov/mjo/mjoindex/romi.cpcolr.1x.txt", timeout=120,
                         headers={"User-Agent": "climate-research-script"})
        r.raise_for_status()
        f.write_text(r.text)
    d = pd.read_csv(f, sep=r"\s+", header=None, names=["y", "m", "d", "h", "pc1", "pc2", "amp"])
    d.index = pd.to_datetime(dict(year=d.y, month=d.m, day=d.d))
    x, y = d.pc2, -d.pc1
    ang = np.degrees(np.arctan2(y, x))
    d["phase"] = (np.floor((ang + 180) / 45).astype(int) % 8) + 1
    return d[["pc1", "pc2", "amp", "phase"]]


def mjo_effect(nat: pd.DataFrame, start: dt.date, end: dt.date) -> dict | None:
    """MJO 위상별 전국 일강수 편차 합성(11.15~1.15, 진폭 ≥ 1, 1991~지난해). 강수는 MJO보다 0~10일 뒤(시차 lag).
    올해 창의 실제 MJO 위상·진폭으로 기대되는 강수 편차 합(창 길이만큼)을 함께 낸다."""
    try:
        mj = mjo_index()
    except Exception as e:      # 내려받기 실패 시 분석을 멈추지 않는다
        log.warning("MJO 지수 없음: %s", type(e).__name__)
        return None
    an = (nat.rn - nat.rn_clim).rename("a")
    mjo_end = mj.index[-1].date()
    rows, rng = [], np.random.default_rng(C.SEED)
    season = lambda ix: ((ix.month == 11) & (ix.day >= 15)) | (ix.month == 12) | ((ix.month == 1) & (ix.day <= 15))
    for lag in (0, 5, 10):
        a = an.shift(-lag).reindex(mj.index)
        d = mj.assign(a=a)
        d = d[season(d.index) & (d.index.year < start.year) & d.a.notna()]
        for ph in range(1, 9):
            sel = d[(d.phase == ph) & (d.amp >= 1.0)].a
            if len(sel) < 20:
                continue
            # 날짜 묶음 부트스트랩 대신 같은 계절 무작위 날짜와 비교한 단측 확률(자기상관 때문에 보수적으로 읽는다)
            pool = d.a.values
            boot = np.array([rng.choice(pool, len(sel)).mean() for _ in range(1000)])
            rows.append(dict(lag=lag, phase=ph, n=int(len(sel)), mean=round(float(sel.mean()), 3),
                             p_wet=round(float(np.mean(boot >= sel.mean())), 3)))
    tab = pd.DataFrame(rows)
    # 올해: 창 시작 10일 전부터 창 끝까지 MJO 상태
    cur = mj.loc[str(start - dt.timedelta(days=10)):str(end)]
    days = []
    for t, r in cur.iterrows():
        days.append(dict(date=str(t.date()), phase=int(r.phase), amp=round(float(r.amp), 2)))
    # 기대 편차: 창의 각 날짜 t에 대해 t−5일의 MJO 위상(진폭 ≥ 1일 때)의 lag 5 합성값
    exp, used = 0.0, 0
    lag5 = tab[tab.lag == 5].set_index("phase")["mean"] if len(tab) else pd.Series(dtype=float)
    for k in range((end - start).days + 1):
        t = pd.Timestamp(start + dt.timedelta(days=k - 5))
        if t in mj.index and mj.loc[t, "amp"] >= 1.0 and int(mj.loc[t, "phase"]) in lag5.index:
            exp += float(lag5[int(mj.loc[t, "phase"])]); used += 1
    win = cur.loc[str(start):str(end)]
    return dict(source="NOAA PSL 실시간 OMI(ROMI, CPC OLR)", data_end=str(mjo_end), composite=tab.to_dict("records"),
                days=days, window_mean_amp=round(float(win.amp.mean()), 2) if len(win) else None,
                window_phases=sorted(set(int(p) for p in win.phase)) if len(win) else [],
                strong_days=int((win.amp >= 1.0).sum()) if len(win) else 0,
                expected_rn=round(exp, 1), expected_days=used)


def pathway(df: pd.DataFrame, nat: pd.DataFrame, ser: pd.DataFrame, start: dt.date, end: dt.date, nino_now: float) -> dict:
    """엔소 → 필리핀해 고기압 → 강수 경로 분해(해 단위, 1979~지난해).
    a: 11월 Niño3.4가 같은 창 필리핀해 해면기압 편차를 바꾸는 기울기, b: Niño3.4를 함께 넣었을 때 필리핀해 지수의 강수 기울기,
    c′: 필리핀해를 통하지 않는 직접 경로. 간접 효과 a·b, 올해 간접 기여 = a·b·(Niño3.4 − 평균). 부트스트랩 90% 구간.
    순환 회귀: 같은 창의 필리핀해·시베리아 고기압 지수로 강수를 회귀해, 올해 실제 순환이 설명하는 강수 편차를 낸다."""
    rn_y = window_rank(nat.rn, start, end, "sum")
    rows = {}
    for y in rn_y.index:
        a, b = str(dt.date(y, start.month, start.day)), str(dt.date(y, end.month, end.day))
        rows[y] = dict(nino=df.loc[f"{y}-11-01":f"{y}-11-30", "nino34"].mean(), phil=df.loc[a:b, "phil_sea"].mean(),
                       sib=df.loc[a:b, "siberian_high"].mean(), rn=rn_y[y])
    d = pd.DataFrame(rows).T
    cur = start.year
    w = ser[str(start):str(end) + " 23:59"]
    d.loc[cur, ["phil", "sib"]] = [float(w.phil_sea.mean()), float(w.siberian_high.mean())]
    h = d.drop(cur).dropna()
    rng = np.random.default_rng(C.SEED + 1)

    def fit(hh):
        a = np.polyfit(hh.nino, hh.phil, 1)[0]
        cb = _ols(hh[["nino", "phil"]].values, hh.rn.values)       # [절편, c′, b]
        return a, cb[2], cb[1]
    a, b, c = fit(h)
    bs = np.array([fit(h.iloc[rng.integers(0, len(h), len(h))]) for _ in range(N_BOOT)])
    dn = nino_now - h.nino.mean()
    ind = bs[:, 0] * bs[:, 1] * dn
    q = lambda v: [round(float(np.percentile(v, 5)), 2), round(float(np.percentile(v, 95)), 2)]
    # 순환 회귀 (같은 창 지수)
    Xc = h[["phil", "sib"]].values
    beta = _ols(Xc, h.rn.values)
    pred_c = np.array([np.r_[1, Xc[k]] @ _ols(np.delete(Xc, k, 0), np.delete(h.rn.values, k)) for k in range(len(h))])
    r2c = 1 - np.sum((h.rn.values - pred_c) ** 2) / np.sum((h.rn.values - h.rn.mean()) ** 2)
    xcur = d.loc[cur, ["phil", "sib"]].values.astype(float)
    circ = beta[1:] * (xcur - h[["phil", "sib"]].mean().values)
    bc = []
    for _ in range(N_BOOT):
        i = rng.integers(0, len(h), len(h))
        bb = _ols(Xc[i], h.rn.values[i]); bc.append(bb[1:] * (xcur - h[["phil", "sib"]].mean().values))
    bc = np.array(bc)
    obs_anom = float(d.loc[cur, "rn"] - h.rn.mean())
    return dict(
        a_nino_phil=round(float(a), 3), a_ci=q(bs[:, 0]), b_phil_rn=round(float(b), 2), b_ci=q(bs[:, 1]),
        c_direct=round(float(c), 2), c_ci=q(bs[:, 2]), nino_dev=round(float(dn), 2),
        indirect=round(float(a * b * dn), 2), indirect_ci=q(ind), direct=round(float(c * dn), 2), direct_ci=q(bs[:, 2] * dn),
        phil_expected_from_nino=round(float(a * dn), 2), phil_now=round(float(xcur[0] - h.phil.mean()), 2),
        circ_phil=round(float(circ[0]), 2), circ_phil_ci=q(bc[:, 0]), circ_sib=round(float(circ[1]), 2), circ_sib_ci=q(bc[:, 1]),
        circ_r2_cv=round(float(r2c), 3), obs_anom=round(obs_anom, 2), n_years=int(len(h)),
    )




def upper_pattern(ds: xr.Dataset, start: dt.date, end: dt.date, df: pd.DataFrame, nat: pd.DataFrame) -> dict:
    """창 평균 500 hPa 고도의 상자 평균(기압능: 한반도·일본, 기압골: 몽골·바이칼)을 1979년 이후 같은 창과 비교한다.
    편차는 1991~2020 같은 창 평균 대비, 순위는 높은 순(기압골은 낮은 순)."""
    z = open_field("z500")
    out = {}
    for key, box in (("ridge", RIDGE), ("trough", TROUGH)):
        s_, n_, w_, e_ = box
        sub = z.sel(lat=slice(s_, n_), lon=slice(w_, e_))
        wgt = np.cos(np.deg2rad(sub.lat))
        series_ = sub.weighted(wgt).mean(("lat", "lon")).to_series()
        vals = {}
        for y in range(C.START_YEAR, start.year):
            w = series_[str(dt.date(y, start.month, start.day)):str(dt.date(y, end.month, end.day))]
            if len(w) == (end - start).days + 1:
                vals[y] = float(w.mean())
        v = pd.Series(vals)
        now = float(box_mean(ds.z500.sel(time=slice(str(start), str(end) + " 18:00")).mean("time"), box))
        base = v.loc[C.CLIM[0]:C.CLIM[1]]
        anom = now - base.mean()
        rank = int((v > now).sum() + 1) if key == "ridge" else int((v < now).sum() + 1)
        nino = pd.Series({y: df.loc[f"{y}-11-01":f"{y}-11-30", "nino34"].mean() for y in v.index})
        rn = window_rank(nat.rn, start, end, "sum").reindex(v.index)
        m = rn.notna()
        out[key] = dict(box=list(box), anom=round(anom, 1), sigma=round(anom / base.std(), 2), rank=rank, n=int(len(v) + 1),
                        r_nino=round(float(np.corrcoef(nino, v)[0, 1]), 3), r_rn=round(float(np.corrcoef(rn[m], v[m])[0, 1]), 3))
    return out


def run(start: dt.date, end: dt.date, hail_times: list[pd.Timestamp]) -> dict:
    from . import fetch as F
    t0 = dt.datetime.combine(start - dt.timedelta(days=5), dt.time(0))
    t1 = dt.datetime.combine(end, dt.time(18))
    ds = load_fields(t0, t1)
    an = anomalies(ds)
    wb = CL.wb2_clim()
    ser = series(ds, an, wb)
    ep = F.kma_daily(start - dt.timedelta(days=5), end)
    stns = F.kma_stations()
    nat = kma_national(ep)
    obs = obs_summary(nat, ep, start, end)
    df = load_indices()
    forcing = pd.read_csv(C.OUT / "forcing_daily.csv", index_col=0, parse_dates=True)
    reg = factor_regression(nat, start, end, df, forcing)
    links = concurrent_links(df, nat, ser, start, end)
    win = slice(str(start), str(end) + " 18:00")
    an_mean = xr.Dataset({"msl": an.msl.sel(time=win).mean("time"), "v850": an.v850.sel(time=win).mean("time"),
                          "u850": an.u850.sel(time=win).mean("time"),
                          "tp": an.tp6.sel(time=win).sum("time") / ((end - start).days + 1)})   # mm/일 편차
    pats = enso_patterns(df, an_mean, start, end, reg["enso_composite"]["nino34_now"])
    path = pathway(df, nat, ser, start, end, reg["enso_composite"]["nino34_now"])
    mjo = mjo_effect(nat, start, end)
    res = dict(upper=upper_pattern(ds, start, end, df, nat), pathway=path, mjo=mjo, obs=obs, stations=station_totals(ep, stns, start, end), regression=reg, links=links,
               hail=hail_env(ds, wb, hail_times), upper_low=upper_low(ds, an),
               series=ser, validation=validate(), ds=ds, an=an, an_mean=an_mean, patterns=pats, wb=wb,
               sources=dict(era5_end=str(ds.time.values[ds.src.values == "ERA5"][-1])[:16].replace("T", " "),
                            ifs_start=str(ds.time.values[ds.src.values == "IFS"][0])[:16].replace("T", " ") if (ds.src.values == "IFS").any() else None,
                            ifs_end=str(ds.time.values[-1])[:16].replace("T", " ")))
    return res
