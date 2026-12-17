"""사례 기간 ASOS 지점별 극값과 날씨 현상 진단.

    python -m src.episode.extremes --start 2026-11-30 --end 2026-12-10

자료: 기상청 ASOS 일자료(사례 기간 + 1973~지난해 11.15~12.31, src/episode/fetch.kma_history),
적설 관측망(목측·레이저, kma_snow), 우박 보고(export.HAIL_REPORTS).
- 같은 날짜 창 순위: 평균기온, 최고기온의 최고, 최저기온의 최고, 창 강수 합, 일강수 최대, 1시간 최다강수, 강수일,
  평균 운량, 흐린 날(일평균 운량 ≥ 8), 일조 합(적은 순)
- 12월 극값: 1973년 이후 해마다 12월 1~31일의 지점 최댓값(일최고기온, 일최저기온의 최고, 일강수, 1시간 강수)을
  올해 12월 값이 넘었는지
- 전국 평균(30년 이상 자료가 있는 지점): 같은 날짜 창 순위
- 강원 영동 대설: 적설 관측망 최대 적설과 ERA5 바람·어는 고도
비교 대상 해는 지점마다 창 날짜의 90% 이상이 관측된 해만 쓴다. 지점은 30개 해 이상이어야 순위를 낸다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json

import numpy as np
import pandas as pd

from .. import config as C
from ..common import get_logger

log = get_logger("episode.extremes")
ROOT = C.DATA / "episode" / "kma"
SITE = C.ROOT / "site" / "data" / "case"
MIN_YEARS = 30
YEONGDONG = {90: "속초", 104: "북강릉", 105: "강릉", 106: "동해", 100: "대관령", 216: "태백"}
# 지표: (열, 집계, 높은 값이 극단인가, 이름, 단위)
METRICS = [
    ("ta", "mean", True, "평균기온", "℃"), ("tx", "max", True, "최고기온의 최고", "℃"), ("tn", "max", True, "최저기온의 최고", "℃"),
    ("tn", "mean", True, "평균 최저기온", "℃"),
    ("rn", "sum", True, "강수량 합", "mm"), ("rn", "max", True, "일강수량 최대", "mm"), ("rn_60m", "max", True, "1시간 최다강수", "mm"),
    ("wet", "sum", True, "강수일(1 mm 이상)", "일"), ("rn_dur", "sum", True, "강수 계속시간 합", "시간"),
    ("ca", "mean", True, "평균 운량", "/10"), ("cloudy", "sum", True, "흐린 날(운량 8 이상)", "일"), ("ss", "sum", False, "일조 합", "시간"),
]
DEC_RECORDS = [("tx", "일최고기온"), ("tn", "일최저기온(높은 쪽)"), ("rn", "일강수량"), ("rn_60m", "1시간 최다강수량")]


def load(start: dt.date, end: dt.date) -> tuple[pd.DataFrame, pd.DataFrame]:
    files = sorted((ROOT / "hist").glob("asos_*_1115_1231.csv"))
    hist = pd.concat([pd.read_csv(f, parse_dates=["date"]) for f in files], ignore_index=True)
    cur = None
    for f in sorted(ROOT.glob("asos_2*_*.csv")):
        a, b = f.stem.split("_")[1:3]
        if dt.datetime.strptime(a, "%Y%m%d").date() <= start and dt.datetime.strptime(b, "%Y%m%d").date() >= end:
            cur = pd.read_csv(f, parse_dates=["date"])
    if cur is None:
        from . import fetch as F
        cur = F.kma_daily(start, end)
    df = pd.concat([hist, cur], ignore_index=True).drop_duplicates(["date", "stn"], keep="last")
    for c in ("rn", "rn_dur", "rn_60m"):
        df[c] = df[c].clip(lower=0)
    df["wet"] = (df.rn >= 1.0).astype(float).where(df.rn.notna())
    df["cloudy"] = (df.ca >= 8.0).astype(float).where(df.ca.notna())
    st = pd.read_csv(ROOT / "stations.csv")
    return df, st


def _windows(df: pd.DataFrame, start: dt.date, end: dt.date) -> pd.DataFrame:
    """지점·해별 같은 날짜 창 집계."""
    n = (end - start).days + 1
    rows = []
    for y in sorted(df.date.dt.year.unique()):
        a = pd.Timestamp(dt.date(y, start.month, start.day))
        b = a + pd.Timedelta(days=n - 1)
        sub = df[(df.date >= a) & (df.date <= b)]
        if sub.empty:
            continue
        g = sub.groupby("stn")
        rec = {"n_ta": g.ta.count(), "n_rn": g.rn.count(), "n_ca": g.ca.count(), "n_ss": g.ss.count()}
        for col, how, _, _, _ in METRICS:
            rec[f"{col}_{how}"] = getattr(g[col], how)(min_count=1) if how == "sum" else getattr(g[col], how)()
        w = pd.DataFrame(rec)
        w["year"] = y
        rows.append(w.reset_index())
    out = pd.concat(rows, ignore_index=True)
    out = out[out.year <= end.year]
    return out, n


def station_ranks(win: pd.DataFrame, n: int, year: int, st: pd.DataFrame) -> pd.DataFrame:
    need = {"ta": "n_ta", "tx": "n_ta", "tn": "n_ta", "rn": "n_rn", "rn_60m": "n_rn", "wet": "n_rn", "rn_dur": "n_rn",
            "ca": "n_ca", "cloudy": "n_ca", "ss": "n_ss"}
    res = []
    for stn, g in win.groupby("stn"):
        cur = g[g.year == year]
        if cur.empty:
            continue
        row = dict(stn=int(stn))
        for col, how, high, _, _ in METRICS:
            k = f"{col}_{how}"
            ok = g[need[col]] >= 0.9 * n
            past = g[ok & (g.year < year)][k].dropna()
            v = cur[k].iloc[0]
            if len(past) < MIN_YEARS or not np.isfinite(v) or not bool(ok[g.year == year].iloc[0]):
                continue
            rank = int((past > v).sum() + 1) if high else int((past < v).sum() + 1)
            row[k] = round(float(v), 1)
            row[f"{k}_rank"] = rank
            row[f"{k}_n"] = int(len(past) + 1)
            row[f"{k}_prev"] = round(float(past.max() if high else past.min()), 1)
            row[f"{k}_prev_year"] = int(g.loc[past.idxmax() if high else past.idxmin(), "year"])
        res.append(row)
    r = pd.DataFrame(res).merge(st, on="stn", how="left")
    return r


def december_records(df: pd.DataFrame, start: dt.date, end: dt.date) -> pd.DataFrame:
    """1973년 이후 해마다 12월(1~31일) 지점 최댓값 vs 올해 12월(창 안) 최댓값."""
    dec = df[df.date.dt.month == 12]
    past = dec[dec.date.dt.year < end.year]
    now = dec[(dec.date >= pd.Timestamp(max(start, dt.date(end.year, 12, 1)))) & (dec.date <= pd.Timestamp(end))]
    out = []
    for col, name in DEC_RECORDS:
        yrs = past.groupby(["stn", past.date.dt.year])[col].count().unstack()
        good = (yrs >= 25).sum(axis=1)                    # 12월 25일 이상 관측한 해의 수
        pv, nv = past.dropna(subset=[col]), now.dropna(subset=[col])     # 값이 모두 빈 지점은 뺀다
        pm = pv.groupby("stn")[col].max()
        pidx = pv.loc[pv.groupby("stn")[col].idxmax()].set_index("stn")
        nm = nv.groupby("stn")[col].max()
        nidx = nv.loc[nv.groupby("stn")[col].idxmax()].set_index("stn")
        for stn in nm.index:
            if good.get(stn, 0) < MIN_YEARS or not np.isfinite(nm[stn]) or stn not in pm.index:
                continue
            if nm[stn] > pm[stn]:
                out.append(dict(stn=int(stn), var=col, name=name, value=round(float(nm[stn]), 1), date=str(nidx.loc[stn, "date"])[:10],
                                prev=round(float(pm[stn]), 1), prev_date=str(pidx.loc[stn, "date"])[:10], n_years=int(good[stn])))
    return pd.DataFrame(out)


def national(df: pd.DataFrame, win: pd.DataFrame, n: int, year: int) -> dict:
    """30년 이상 자료가 있는 지점들의 평균으로 만든 전국 값과 같은 날짜 창 순위(같은 지점 묶음)."""
    keep = win[(win.n_ta >= 0.9 * n)].groupby("stn").year.nunique()
    stns = keep[keep >= MIN_YEARS + 10].index
    w = win[win.stn.isin(stns)]
    # 해마다 그 지점 묶음의 70% 이상이 있어야 비교한다
    cnt = w.groupby("year").stn.nunique()
    yrs = cnt[cnt >= 0.7 * len(stns)].index
    out = {"n_stations": int(len(stns)), "years": [int(y) for y in yrs]}
    for col, how, high, label, unit in METRICS:
        k = f"{col}_{how}"
        s = w[w.year.isin(yrs)].groupby("year")[k].mean()
        if year not in s.index:
            continue
        past = s.drop(year)
        v = float(s[year])
        base = past.loc[C.CLIM[0]:C.CLIM[1]]
        out[k] = dict(label=label, unit=unit, value=round(v, 2), normal=round(float(base.mean()), 2),
                      rank=int((past > v).sum() + 1) if high else int((past < v).sum() + 1), n=int(len(s)),
                      prev=dict(year=int(past.idxmax() if high else past.idxmin()), v=round(float(past.max() if high else past.min()), 2)),
                      series=[dict(year=int(y), v=round(float(x), 2)) for y, x in s.items()])
    return out


def daily_national(df: pd.DataFrame, start: dt.date, end: dt.date, stns) -> list:
    """창 앞뒤 일별 전국 평균(같은 지점 묶음)과 평년(1991~2020 같은 날짜) 대비."""
    sub = df[df.stn.isin(stns)]
    t0 = pd.Timestamp(start) - pd.Timedelta(days=5)
    days = pd.date_range(t0, end)
    rows = []
    for d in days:
        cur = sub[sub.date == d]
        clim = sub[(sub.date.dt.month == d.month) & (sub.date.dt.day == d.day) & sub.date.dt.year.between(*C.CLIM)]
        rows.append(dict(date=str(d.date()), ta=round(float(cur.ta.mean()), 1), ta_n=round(float(clim.ta.mean()), 1),
                         tx=round(float(cur.tx.mean()), 1), tn=round(float(cur.tn.mean()), 1),
                         rn=round(float(cur.rn.mean()), 1), rn_n=round(float(clim.rn.mean()), 1),
                         ca=round(float(cur.ca.mean()), 1), ca_n=round(float(clim.ca.mean()), 1),
                         ss=round(float(cur.ss.mean()), 1), ss_n=round(float(clim.ss.mean()), 1),
                         wet_frac=round(float((cur.rn >= 1).mean()), 2)))
    return rows


def snow(start: dt.date, end: dt.date) -> dict | None:
    from . import fetch as F
    d = F.kma_snow(start, end, fetch=False)       # 내려받기는 따로(서버가 동시 요청을 끊는다)
    if d is None or d.empty:
        return None
    d = d.dropna(subset=["sd"])
    mx = d.loc[d.groupby("stn").sd.idxmax()]
    top = mx.sort_values("sd", ascending=False).head(25)
    gw = mx[(mx.lat > 37.0) & (mx.lon > 128.3) & (mx.lat < 38.7)].sort_values("sd", ascending=False)
    times = sorted(d.time.unique())
    # 강원 영동 산간에서 적설이 가장 많았던 지점의 시각별 적설
    ser, onset = [], None
    if len(gw):
        s0 = int(gw.iloc[0].stn)
        ser = [dict(time=str(t)[:16], sd=float(v)) for t, v in d[d.stn == s0].set_index("time").sd.items()]
        on = d[d.stn.isin(gw.stn) & (d.sd >= 1.0)]
        onset = str(on.time.min())[:16] if len(on) else None      # 영동 산간 어딘가에 1 cm 이상 처음 쌓인 시각(KST)
    return dict(n_stations=int(d.stn.nunique()), n_times=len(times), first=str(times[0])[:16], last=str(times[-1])[:16],
                top=[dict(stn=int(r.stn), name=r["name"], lat=r.lat, lon=r.lon, sd=r.sd, time=str(r.time)[:16]) for _, r in top.iterrows()],
                gangwon=[dict(stn=int(r.stn), name=r["name"], lat=r.lat, lon=r.lon, sd=r.sd, time=str(r.time)[:16]) for _, r in gw.head(15).iterrows()],
                series=ser, onset=onset, n_snow=int((mx.sd >= 1).sum()))


def yeongdong_flow(start: dt.date, end: dt.date) -> list:
    """영동 앞바다 850 hPa 바람·기온, 0℃ 고도, 북쪽(45°N)·남쪽(32°N) 해면기압 차 (ERA5 0.25° 6시간 → 일평균)."""
    from .analyze import load_fields
    ds = load_fields(dt.datetime.combine(start, dt.time(0)), dt.datetime.combine(end, dt.time(18)))
    p = ds.sel(lat=37.75, lon=129.0, method="nearest")
    q = ds.sel(lat=37.75, lon=128.75, method="nearest")
    d = pd.DataFrame({"u850": p.u850.values, "v850": p.v850.values, "t850": p.t850.values, "frz": q.frz.values, "tp6": q.tp6.values,
                      "dp": ds.msl.sel(lat=45, lon=128, method="nearest").values - ds.msl.sel(lat=32, lon=128, method="nearest").values},
                     index=pd.DatetimeIndex(ds.time.values) + pd.Timedelta(hours=9))        # KST 날짜로 묶는다
    g = d.resample("1D").agg({"u850": "mean", "v850": "mean", "t850": "mean", "frz": "mean", "tp6": "sum", "dp": "mean"})
    g = g[d.u850.resample("1D").count() == 4]          # 6시간 4개가 다 있는 KST 날만
    return [dict(date=str(t.date()), **{k: round(float(v), 1) for k, v in r.items()}) for t, r in g.iterrows()]


def sentences(r: dict) -> list[str]:
    nat, rk, rec = r["national"], r["stations"], r["dec_records"]
    start, end = r["start"], r["end"]
    out = []
    def nt(k, word):
        x = nat.get(k)
        if not x:
            return ""
        return f"{word} {x['value']:.1f}{x['unit']}(평년 {x['normal']:.1f}, {x['n']}개 해 중 {x['rank']}위)"
    out.append(f"전국 {nat['n_stations']}개 지점 평균({start[5:].replace('-', '.')}~{end[5:].replace('-', '.')}): "
               + ", ".join(v for v in (nt("ta_mean", "평균기온"), nt("tn_mean", "평균 최저기온"), nt("rn_sum", "강수량"),
                                       nt("wet_sum", "강수일"), nt("ca_mean", "평균 운량"), nt("cloudy_sum", "흐린 날"),
                                       nt("ss_sum", "일조(적은 순)")) if v) + ".")
    n_st = len(rk)
    for k, label in (("ta_mean", "평균기온"), ("tn_max", "최저기온의 최고"), ("tx_max", "최고기온의 최고"), ("rn_sum", "강수량"),
                     ("rn_max", "일강수량"), ("cloudy_sum", "흐린 날"), ("ss_sum", "일조(적은 순)")):
        if f"{k}_rank" in rk:
            n1 = int((rk[f"{k}_rank"] == 1).sum())
            n3 = int((rk[f"{k}_rank"] <= 3).sum())
            m = int(rk[f"{k}_rank"].notna().sum())
            out.append(f"지점별 같은 날짜 창 {label}: {m}개 지점 중 1위 {n1}곳, 3위 안 {n3}곳.")
    if len(rec):
        for v, g in rec.groupby("name"):
            ex = g.sort_values("value", ascending=False).head(4)
            out.append(f"12월 극값(1973년 이후) 경신 — {v}: {len(g)}개 지점("
                       + ", ".join(f"{x.stn_name} {x.value:g}({x.date[5:].replace('-', '.')}, 종전 {x.prev:g})" for x in ex.itertuples()) + ").")
    sn = r.get("snow")
    if sn and sn["gangwon"]:
        g = sn["gangwon"][:5]
        out.append(f"적설 관측망({sn['n_stations']}개 지점, {sn['n_times']}개 시각): 강원 영동·산간 최대 적설 " + ", ".join(f"{x['name']} {x['sd']:g} cm" for x in g)
                   + (f". 1 cm 이상 처음 쌓인 시각은 {sn['onset'][5:10].replace('-', '.')} {sn['onset'][11:13]}시(KST)." if sn.get("onset") else "."))
    yd = r.get("yeongdong") or []
    east = [x for x in yd if x["u850"] < 0]
    if east:
        cold = [x for x in east if x["frz"] < 800]
        out.append(f"영동 앞바다 850 hPa 동풍(동서풍 음수)이 {len(east)}일({east[0]['date'][5:].replace('-', '.')}~{east[-1]['date'][5:].replace('-', '.')}) 이어졌고, "
                   f"이때 북쪽(45°N)-남쪽(32°N) 해면기압 차는 평균 {np.mean([x['dp'] for x in east]):+.0f} hPa(북고남저)였다. "
                   + "영동 산간 0℃ 고도(일평균)는 " + ", ".join(f"{x['date'][5:].replace('-', '.')} {x['frz']:,.0f} m" for x in east)
                   + ": 동풍이 산에 부딪혀 올라가며 내린 강수가 0℃ 고도보다 높은 산간에서 눈이 됐다"
                   + (f"(0℃ 고도가 800 m 아래로 내려간 {', '.join(x['date'][5:].replace('-', '.') for x in cold)}에는 낮은 산간까지)." if cold else "."))
    return out


def run(start: dt.date, end: dt.date) -> dict:
    df, st = load(start, end)
    win, n = _windows(df, start, end)
    rk = station_ranks(win, n, end.year, st)
    rec = december_records(df, start, end)
    if len(rec):
        rec = rec.merge(st.rename(columns={"name": "stn_name"}), on="stn", how="left")
    nat = national(df, win, n, end.year)
    keep = win[(win.n_ta >= 0.9 * n)].groupby("stn").year.nunique()
    stns = keep[keep >= MIN_YEARS + 10].index
    try:
        sn = snow(start, end)
    except Exception as e:      # 적설 망이 응답하지 않아도 나머지는 낸다
        log.warning("적설 자료 없음: %s", type(e).__name__)
        sn = None
    r = dict(generated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), start=str(start), end=str(end), n_days=n,
             national={k: v for k, v in nat.items()}, stations=rk, dec_records=rec, snow=sn,
             daily=daily_national(df, start, end, stns), yeongdong=yeongdong_flow(start - dt.timedelta(days=1), end))
    r["sentences"] = sentences(r)
    for s in r["sentences"]:
        log.info(s)
    site = dict(r)
    site["stations"] = json.loads(rk.to_json(orient="records", force_ascii=False))
    site["dec_records"] = json.loads(rec.to_json(orient="records", force_ascii=False)) if len(rec) else []
    site["metrics"] = [dict(key=f"{c}_{h}", label=l, unit=u, high=hi) for c, h, hi, l, u in METRICS]
    from ..export import _dump
    _dump(site, SITE / "extremes.json")
    slim = {k: v for k, v in site.items() if k not in ("stations",)}
    slim["national"] = {k: ({kk: vv for kk, vv in v.items() if kk != "series"} if isinstance(v, dict) else v) for k, v in site["national"].items()}
    (C.OUT / f"case_{end:%Y-%m}_extremes.json").write_text(json.dumps(slim, ensure_ascii=False, indent=1))
    return r


def main() -> None:
    ap = argparse.ArgumentParser(description="사례 기간 ASOS 지점 극값")
    ap.add_argument("--start", default="2026-11-30")
    ap.add_argument("--end", default="2026-12-10")
    a = ap.parse_args()
    run(dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.end))


if __name__ == "__main__":
    main()
