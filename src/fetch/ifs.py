"""ERA5가 아직 없는 최근 날짜를 ECMWF IFS 공개 분석장으로 채운다 (익명 공개 자료, 키 불필요).

ERA5(ERA5T)는 약 5일 늦게 나온다. 그 사이의 날짜는 IFS 현업 분석장(0시간 예보)으로 ERA5 일파일과 같은 모양의
하루 파일을 만들어 `data/ifs/YYYY/YYYYMMDD.nc`에 따로 둔다. ERA5 일파일(`data/arco`)과 섞지 않으므로,
ERA5가 나오면 병합 단계(merge)가 저절로 ERA5를 쓰고 IFS 파일은 비교 검증에만 쓴다.

정의를 ERA5 쪽에 맞춘 방법
- 기압면, 해면기압, 눈 깊이, 토양수분: 00/06/12/18 UTC 분석장 평균 (ERA5 쪽과 같은 시각)
- 2 m 기온, 지표기온: 네 번의 분석장과 각 3시간 예보, 하루 8시각 평균 (ERA5 쪽은 24시각 평균)
- 강수: 네 번의 0~6시간 예보 누적의 합 (00~24 UTC. ERA5 쪽은 23~23 UTC로 1시간 어긋난다)

공개 자료에 없는 항목(해수면온도, 해빙, 30 hPa 고도)과 지면 모형이 ERA5와 다른 항목(눈 깊이, 토양수분)은
마지막 ERA5 값에 기대어 만든다(`load`). 어떤 방법을 썼는지는 METHOD에 적고 대시보드에 그대로 싣는다.
"""
from __future__ import annotations

import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from .. import config as C
from ..common import atomic_to_netcdf, get_logger
from . import arco_raw as A

log = get_logger("fetch.ifs")
BUCKET = "ecmwf-open-data"
PL_PARAM = {"geopotential": "gh", "u_component_of_wind": "u", "v_component_of_wind": "v", "temperature": "t",
            "specific_humidity": "q"}
SFC = {"msl": ("msl", "sfc", None), "sd": ("sd", "sfc", None), "swvl1": ("vsw", "sol", 1)}
DIURNAL = {"t2m": ("2t", "sfc", None), "skt": ("skt", "sfc", None)}      # 하루 8시각(분석 4 + 3시간 예보 4)
MISSING = ("sst", "ci")             # 공개 자료에 없어 마지막 ERA5 편차를 이어 쓰는 장 (merge._persist_anomaly)
MISSING_LEVEL = 30                  # 공개 자료에 없는 극관 고도 층 (10, 50 hPa의 변화로 추정)
ANCHORED = ("sd", "swvl1")          # 마지막 ERA5 값 + IFS의 그 뒤 변화량
ANCHOR_DAYS = 3                     # 기준으로 삼는 마지막 ERA5 날 수
# 지상 기온은 지면 과정 차이로 지역마다 한쪽으로 치우친다(2026-12-01~16: 한반도 −0.57±0.21°C, 몽골 +0.86±0.38°C,
# 16일 모두 같은 부호). 격자마다 최근 겹치는 날의 평균 차를 뺀다
BIAS = ("t2m", "skt")
BIAS_DAYS = 10
MAX_GAP = 12                        # 이보다 길게 비면 IFS로 채우지 않는다(지속 가정이 깨진다)
METHOD = {
    "기압면·해면기압": "IFS 분석장 00/06/12/18 UTC 평균",
    "2 m 기온·지표기온": "IFS 분석장과 3시간 예보, 하루 8시각 평균에서 최근 10일의 격자별 평균 차(IFS − ERA5)를 뺌",
    "강수": "IFS 0~6시간 예보 누적의 합",
    "눈 깊이·토양수분": "마지막 ERA5 값 + IFS의 그 뒤 변화량(지면 모형이 달라 수준 차이를 뺀다)",
    "해수면온도·해빙": "공개 자료에 없어 마지막 ERA5 날의 편차를 이어 씀(지속)",
    "극관 고도 30 hPa": "공개 자료에 없어 마지막 ERA5 값 + 10·50 hPa 변화의 내삽",
}

_FS = None


def _fs():
    global _FS
    if _FS is None:
        import gcsfs
        _FS = gcsfs.GCSFileSystem(token="anon")
    return _FS


def _url(run: dt.datetime, step: int, ext: str) -> str:
    return f"{BUCKET}/{run:%Y%m%d}/{run:%H}z/ifs/0p25/oper/{run:%Y%m%d%H}0000-{step}h-oper-fc.{ext}"


def _decode(msg: bytes) -> np.ndarray:
    """GRIB 한 장을 ERA5 원자료와 같은 배열(북→남, 0°E부터)로 푼다."""
    import eccodes
    h = eccodes.codes_new_from_message(msg)
    try:
        nj, ni = eccodes.codes_get(h, "Nj"), eccodes.codes_get(h, "Ni")
        lat0 = eccodes.codes_get(h, "latitudeOfFirstGridPointInDegrees")
        lon0 = eccodes.codes_get(h, "longitudeOfFirstGridPointInDegrees")
        eccodes.codes_set(h, "missingValue", 9.999e20)
        v = eccodes.codes_get_values(h).reshape(nj, ni)
    finally:
        eccodes.codes_release(h)
    assert (nj, ni) == (A.NLAT, A.NLON) and lat0 > 0, "예상과 다른 IFS 격자"
    v = np.where(v > 1e20, np.nan, v).astype("float32")
    return np.roll(v, int(round((lon0 % 360) / 0.25)), axis=1) if lon0 % 360 else v


def read(run: dt.datetime, step: int, want: list[tuple]) -> dict[tuple, np.ndarray]:
    """색인 파일로 필요한 GRIB 메시지만 바이트 범위로 읽는다. want: (param, levtype, level)."""
    fs = _fs()
    pick = {}
    for line in fs.cat(_url(run, step, "index")).decode().splitlines():
        if line.strip():
            e = json.loads(line)
            k = (e["param"], e["levtype"], int(e["levelist"]) if "levelist" in e else None)
            if k in want:
                pick[k] = e
    miss = [w for w in want if w not in pick]
    if miss:
        raise KeyError(f"IFS {run:%Y%m%d%H} +{step}h에 없는 항목: {miss}")
    keys = list(pick)
    blobs = fs.cat_ranges([_url(run, step, "grib2")] * len(keys), [pick[k]["_offset"] for k in keys],
                          [pick[k]["_offset"] + pick[k]["_length"] for k in keys])
    for b in blobs:
        if isinstance(b, Exception):
            raise b
    return {k: _decode(bytes(b)) for k, b in zip(keys, blobs)}


def day_path(date: dt.date) -> Path:
    return C.DATA / "ifs" / f"{date:%Y}" / f"{date:%Y%m%d}.nc"


def _runs(date: dt.date) -> list[dt.datetime]:
    return [dt.datetime(date.year, date.month, date.day, h) for h in A.H6]


def available(date: dt.date) -> bool:
    """그날 네 번의 분석과 6시간 예보가 모두 올라왔는지 (18 UTC 것은 다음 날 00:30 UTC쯤 올라온다)."""
    fs = _fs()
    return all(fs.exists(_url(r, s, "index")) for r in _runs(date) for s in (0, 3, 6))


def _param(it: A.Item) -> tuple:
    if it.key in SFC:
        return SFC[it.key]
    if it.key in DIURNAL:
        return DIURNAL[it.key]
    _, var, lev = it.path.split("/")
    return PL_PARAM[var], "pl", int(lev[:-3])


def fetch_day(date: dt.date) -> str:
    out = day_path(date)
    if out.exists():
        return "skip"
    its = [it for it in A.items() if it.key not in MISSING and it.key != f"cap{MISSING_LEVEL}"]
    inst = {it.key: _param(it) for it in its if it.key not in C.PRECIP_FIELDS}
    parts: dict[str, list] = {it.key: [] for it in its}
    sub = {it.key: (slice(it.rows[0], it.rows[1] + 1), slice(it.cols[0], it.cols[1] + 1)) for it in its}
    tp = ("tp", "sfc", None)
    for r in _runs(date):
        f0 = read(r, 0, sorted(set(inst.values()), key=str))
        f3 = read(r, 3, list(DIURNAL.values()))
        rain = read(r, 6, [tp])[tp]
        for k, p in inst.items():
            v = f0[p] * C.G if p[0] == "gh" else f0[p]      # reduce_day가 지오퍼텐셜을 g로 나눈다
            parts[k].append(v[sub[k]])
            if k in DIURNAL:
                parts[k].append(f3[p][sub[k]])
        for k in C.PRECIP_FIELDS:
            parts[k].append(np.maximum(rain, 0)[sub[k]])
    arrs = {k: np.stack(v) for k, v in parts.items()}
    # 30 hPa 극관 고도가 없어 reduce_day의 극관 묶음에는 결측 자리를 넣는다
    capit = next(i for i in A.items() if i.key == f"cap{MISSING_LEVEL}")
    arrs[capit.key] = np.full((1, capit.rows[1] - capit.rows[0] + 1, A.NLON), np.nan, dtype="float32")
    ds = A.reduce_day(arrs, its + [capit]).expand_dims(time=[np.datetime64(date, "ns")])
    ds.attrs["source"] = "ECMWF IFS open data (0h analysis; t2m/skt +3h; tp 0-6h)"
    atomic_to_netcdf(ds, out)
    return "ok"


def latest_available(after: dt.date) -> dt.date:
    """after 다음 날부터 이어서 받을 수 있는 마지막 날."""
    d, today = after, dt.datetime.now(dt.timezone.utc).date()
    while d + dt.timedelta(days=1) < today and (d - after).days < MAX_GAP and \
            (day_path(d + dt.timedelta(days=1)).exists() or available(d + dt.timedelta(days=1))):
        d += dt.timedelta(days=1)
    return d


def run(era5_end: dt.date, end: dt.date | None = None) -> dt.date:
    """ERA5 끝 다음 날부터 받는다. 기준값(ANCHOR_DAYS)과 비교 검증을 위해 최근 ERA5 날들(BIAS_DAYS)의 IFS도 함께 받는다."""
    last = latest_available(era5_end)
    if end is not None:
        last = min(last, end)
    if last <= era5_end:
        log.info("ERA5(%s) 뒤에 채울 IFS 날짜가 없다", era5_end)
        return era5_end
    days = [d.date() for d in pd.date_range(era5_end - dt.timedelta(days=BIAS_DAYS - 1), last)]
    todo = [d for d in days if not day_path(d).exists()]
    if todo:
        with ThreadPoolExecutor(2) as ex:
            list(ex.map(fetch_day, todo))
    log.info("IFS 분석장 %s~%s (새로 %d일)", era5_end + dt.timedelta(days=1), last, len(todo))
    return last


def load(days: list[dt.date], era5_end: dt.date) -> xr.Dataset:
    """IFS 날짜들을 ERA5 일파일과 같은 변수 묶음으로 돌려준다. 빠진 항목은 마지막 ERA5 값에 기대어 채운다."""
    raw = xr.concat([xr.open_dataset(day_path(d)).load() for d in days], "time")
    back = [era5_end - dt.timedelta(days=i) for i in range(ANCHOR_DAYS)][::-1]
    e = xr.concat([xr.open_dataset(A.day_path(d)).load() for d in back], "time")
    f = xr.concat([xr.open_dataset(day_path(d)).load() for d in back], "time")
    last = e.isel(time=-1, drop=True)
    for n in MISSING:            # 자리만 채운다. 편차 지속은 평년값이 있는 병합 단계에서 한다
        raw[n] = last[n].expand_dims(time=raw.time).copy()
    for n in ANCHORED:
        raw[n] = (raw[n] + (e[n] - f[n]).mean("time")).clip(min=0).where(last[n].notnull()).transpose(*raw[n].dims)
    # 30 hPa: 10·50 hPa 변화를 ln p로 내삽한다
    d10, d50 = (raw.pcap.sel(level=l, drop=True) - f.pcap.sel(level=l, drop=True).isel(time=-1, drop=True) for l in (10, 50))
    w = np.log(50 / MISSING_LEVEL) / np.log(50 / 10)
    est = last.pcap.sel(level=MISSING_LEVEL, drop=True) + w * d10 + (1 - w) * d50
    raw["pcap"] = xr.where(raw.level == MISSING_LEVEL, est, raw.pcap).transpose("time", "level").astype("float32")
    # 지상 기온의 격자별 편향
    both = [era5_end - dt.timedelta(days=i) for i in range(BIAS_DAYS)]
    both = [d for d in both if A.day_path(d).exists() and day_path(d).exists()]
    diff = []
    for d in both:
        with xr.open_dataset(A.day_path(d)) as a, xr.open_dataset(day_path(d)) as b:
            diff.append((b[list(BIAS)] - a[list(BIAS)]).isel(time=0, drop=True).load())
    bias = xr.concat(diff, "k").mean("k")
    for n in BIAS:
        raw[n] = (raw[n] - bias[n]).transpose(*raw[n].dims).astype("float32")
    return raw


def compare(days: list[dt.date]) -> pd.DataFrame:
    """두 자료가 다 있는 날의 차이(IFS − ERA5). 병합할 때처럼 채운 항목은 그 날 앞의 ERA5를 기준으로 만든 값으로 본다."""
    rows = []
    for d in days:
        if not (A.day_path(d).exists() and day_path(d).exists()):
            continue
        with xr.open_dataset(A.day_path(d)) as a, xr.open_dataset(day_path(d)) as b:
            for n in b.data_vars:
                if n == "u1060":
                    x, y = np.atleast_1d(a[n].values), np.atleast_1d(b[n].values)
                elif n == "pcap":
                    lv = [l for l in C.PCAP_LEVELS if l != MISSING_LEVEL]
                    x, y = a[n].sel(level=lv).values.ravel(), b[n].sel(level=lv).values.ravel()
                else:
                    x, y = a[n].values.ravel(), b[n].values.ravel()
                ok = np.isfinite(x) & np.isfinite(y)
                dd = y[ok] - x[ok]
                rows.append(dict(date=str(d), field=n, bias=float(dd.mean()), rmse=float(np.sqrt((dd ** 2).mean())),
                                 corr=float(np.corrcoef(x[ok], y[ok])[0, 1]) if ok.sum() > 2 else np.nan))
    return pd.DataFrame(rows)


CHECK = {"z500": ("500 hPa 고도", "m"), "msl": ("해면기압", "hPa"), "t850": ("850 hPa 기온", "°C"),
         "u250": ("250 hPa 동서풍", "m/s"), "t2m": ("2 m 기온", "°C"), "tp": ("동아시아 일강수", "mm"),
         "z10": ("10 hPa 고도", "m"), "t10": ("10 hPa 기온", "°C")}


def check(era5_end: dt.date, ndays: int = 10) -> dict | None:
    """최근 겹치는 날들의 IFS − ERA5 차이 요약. 표는 outputs/validation_ifs.csv에 남긴다."""
    df = compare([era5_end - dt.timedelta(days=i) for i in range(ndays)][::-1])
    if df.empty:
        return None
    C.OUT.mkdir(exist_ok=True)
    df.round(4).to_csv(C.OUT / "validation_ifs.csv", index=False)
    g = df.groupby("field")[["bias", "rmse", "corr"]].mean()
    return dict(start=df.date.min(), end=df.date.max(), n=int(df.date.nunique()),
                fields={k: dict(label=l, unit=u, **{c: round(float(g.loc[k, c]), 4) for c in g}) for k, (l, u) in CHECK.items()})


if __name__ == "__main__":
    import sys
    a, b = (dt.date.fromisoformat(s) for s in sys.argv[1:3])
    for d in pd.date_range(a, b).date:
        print(d, fetch_day(d))
