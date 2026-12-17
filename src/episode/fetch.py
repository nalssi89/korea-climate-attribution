"""사례 분석 자료 수집. 이미 받은 날짜·시각은 건너뛰어, 다시 실행하면 이어받는다.

- ERA5: Google ARCO-ERA5 원시 netCDF(익명). 0.25° → [1,2,1] 평활 후 0.5° 추출. 6시간 순간값, 강수는 1시간 누적을 모아 6시간 합.
- IFS: ECMWF 공개 자료(gs://ecmwf-open-data, 익명) 0시간 예보. 색인 파일로 필요한 GRIB 메시지만 바이트 범위로 읽는다.
  6시간 강수는 6시간 전 실행의 6시간 예보 누적값(tp)으로 만든다.
- KMA ASOS 일자료: 전 지점, 사례 기간. 지점 위치는 지점 정보 API로 받는다.
"""
from __future__ import annotations

import datetime as dt
import time
import json
import os

import numpy as np
import pandas as pd
import xarray as xr

from .. import config as C
from ..common import atomic_to_netcdf, get_logger
from ..fetch import arco_raw as A
from . import HOURS, LAT, LON

log = get_logger("episode.fetch")
ROOT = C.DATA / "episode"
R0, R1 = int(round((90 - LAT[0]) / 0.25)), int(round((90 - LAT[-1]) / 0.25))     # 원자료 줄 (북→남)
C0, C1 = int(round(LON[0] / 0.25)), int(round(LON[-1] / 0.25))
IFS_BUCKET = "ecmwf-open-data"
IFS_PL = (1000, 925, 850, 700, 600, 500, 400, 300)          # 수증기 수송 적분, 0°C 고도 계산에 쓰는 층


def _thin(a: np.ndarray) -> np.ndarray:
    """(…, 줄, 칸) 0.25° 배열을 [1,2,1] 평활한 뒤 0.5° 간격으로 뽑는다. 가장자리는 그대로 둔다."""
    b = a.copy()
    b[..., 1:-1, :] = 0.25 * a[..., :-2, :] + 0.5 * a[..., 1:-1, :] + 0.25 * a[..., 2:, :]
    c = b.copy()
    c[..., :, 1:-1] = 0.25 * b[..., :, :-2] + 0.5 * b[..., :, 1:-1] + 0.25 * b[..., :, 2:]
    return c[..., ::2, ::2]


# ------------------------------------------------------------------ ERA5
def _era5_items() -> list[A.Item]:
    rows, cols = (R0, R1), (C0, C1)
    sl = {"msl": "mean_sea_level_pressure", "t2m": "2m_temperature", "tcwv": "total_column_water_vapour",
          "ivt_u": "vertical_integral_of_eastward_water_vapour_flux",
          "ivt_v": "vertical_integral_of_northward_water_vapour_flux",
          "cape": "convective_available_potential_energy", "frz": "zero_degree_level"}
    pl = {"z500": ("geopotential", 500), "t500": ("temperature", 500), "t700": ("temperature", 700),
          "t850": ("temperature", 850), "u850": ("u_component_of_wind", 850), "v850": ("v_component_of_wind", 850),
          "q850": ("specific_humidity", 850), "u250": ("u_component_of_wind", 250),
          "v250": ("v_component_of_wind", 250), "w500": ("vertical_velocity", 500)}
    its = [A.Item(k, f"SL/{v}/surface.nc", HOURS, rows, "case", cols) for k, v in sl.items()]
    its += [A.Item(k, f"PL/{v}/{lev}.nc", HOURS, rows, "case", cols) for k, (v, lev) in pl.items()]
    its.append(A.Item("tp1h", "SL/total_precipitation/surface.nc", A.H24, rows, "case", cols))
    its.append(A.Item("sst", "SL/sea_surface_temperature/surface.nc", (0,), rows, "case", cols))
    return its


def _era5_convert(k: str, a: np.ndarray) -> np.ndarray:
    if k == "msl":
        return a / 100.0
    if k in ("t2m", "t500", "t700", "t850", "sst"):
        return a - 273.15
    if k == "z500":
        return a / C.G
    if k == "q850":
        return a * 1000.0
    if k == "tp1h":
        return a * 1000.0
    return a


def era5_day(d: dt.date) -> str:
    out = ROOT / "era5" / f"{d:%Y%m%d}.nc"
    if out.exists():
        return "skip"
    its = _era5_items()
    arrs = A.read_items(d, its)
    t6 = [np.datetime64(dt.datetime(d.year, d.month, d.day, h), "ns") for h in HOURS]
    t1 = [np.datetime64(dt.datetime(d.year, d.month, d.day, h), "ns") for h in range(24)]
    ds = xr.Dataset(coords=dict(time=t6, time1h=t1, lat=LAT, lon=LON))
    for it in its:
        a = _thin(_era5_convert(it.key, arrs[it.key].astype("float32")))
        if it.key == "tp1h":
            ds["tp1h"] = (("time1h", "lat", "lon"), a)
        elif it.key == "sst":
            ds["sst"] = (("lat", "lon"), a[0])
        else:
            ds[it.key] = (("time", "lat", "lon"), a)
    ds.attrs["source"] = "ERA5 (Google ARCO-ERA5 raw), 0.25° → 0.5°"
    atomic_to_netcdf(ds, out)
    return "ok"


def era5(start: dt.date, end: dt.date) -> dt.date | None:
    """start-1일(첫 6시간 강수용)부터 end까지 받는다. 실제로 받은 마지막 날을 돌려준다."""
    latest = A.latest_complete_date()
    last = min(end, latest)
    days = pd.date_range(start - dt.timedelta(days=1), last).date
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(era5_day, days))
    log.info("ERA5 사례 자료 %s~%s: 새로 %d일", days[0], last, sum(r == "ok" for r in res))
    return last


# ------------------------------------------------------------------ IFS 공개 자료
_FS = None


def _fs():
    global _FS
    if _FS is None:
        import gcsfs
        _FS = gcsfs.GCSFileSystem(token="anon")
    return _FS


def _ifs_path(run: dt.datetime, step: int, ext: str) -> str:
    return f"{IFS_BUCKET}/{run:%Y%m%d}/{run:%H}z/ifs/0p25/oper/{run:%Y%m%d%H}0000-{step}h-oper-fc.{ext}"


def _ifs_read(run: dt.datetime, step: int, want: list[tuple]) -> dict:
    """want: (param, levtype, level 또는 None). 돌려주는 값: 같은 열쇠 -> (721, 1440) 배열."""
    import eccodes
    fs = _fs()
    idx = [json.loads(l) for l in fs.cat(_ifs_path(run, step, "index")).decode().splitlines() if l.strip()]
    pick = {}
    for e in idx:
        key = (e["param"], e["levtype"], int(e["levelist"]) if "levelist" in e else None)
        if key in want:
            pick[key] = e
    miss = [w for w in want if w not in pick]
    if miss:
        raise KeyError(f"IFS {run:%Y%m%d%H} +{step}h 없는 항목: {miss}")
    keys = list(pick)
    path = _ifs_path(run, step, "grib2")
    blobs = fs.cat_ranges([path] * len(keys), [pick[k]["_offset"] for k in keys],
                          [pick[k]["_offset"] + pick[k]["_length"] for k in keys])
    out = {}
    for k, b in zip(keys, blobs):
        if isinstance(b, Exception):
            raise b
        h = eccodes.codes_new_from_message(bytes(b))
        try:
            nj, ni = eccodes.codes_get(h, "Nj"), eccodes.codes_get(h, "Ni")
            v = eccodes.codes_get_values(h).reshape(nj, ni).astype("float32")
            lat0 = eccodes.codes_get(h, "latitudeOfFirstGridPointInDegrees")
            lon0 = eccodes.codes_get(h, "longitudeOfFirstGridPointInDegrees")
        finally:
            eccodes.codes_release(h)
        assert (nj, ni) == (A.NLAT, A.NLON) and lat0 > 0, "예상과 다른 IFS 격자"
        if lon0 % 360:                              # 공개 자료는 180°부터 시작한다: ERA5와 같은 0°E 시작으로 돌린다
            v = np.roll(v, int(round((lon0 % 360) / 0.25)), axis=1)
        out[k] = v
    return out


def _freezing_height(t: np.ndarray, z: np.ndarray, t2: np.ndarray, orog: np.ndarray) -> np.ndarray:
    """0°C 고도(지면 위, m). t, z: (층, …) 아래층부터, 지면보다 낮은 층은 nan. 지면 기온이 0°C 이하면 0."""
    zs = np.concatenate([orog[None], z], 0)
    ts = np.concatenate([t2[None], t], 0)
    out = np.full(t2.shape, np.nan, dtype="float32")
    done = t2 <= 0
    out[done] = 0.0
    for k in range(ts.shape[0] - 1):
        a, b = ts[k], ts[k + 1]
        za, zb = zs[k], zs[k + 1]
        ok = ~done & np.isfinite(a) & np.isfinite(b) & (a > 0) & (b <= 0)
        f = np.where(ok, a / np.where(a - b == 0, 1, a - b), 0)
        out[ok] = (za + f * (zb - za) - orog)[ok]
        done |= ok
    return out


def ifs_time(t: dt.datetime, orog: np.ndarray) -> xr.Dataset | None:
    out = ROOT / "ifs" / f"{t:%Y%m%d%H}.nc"
    if out.exists():
        with xr.open_dataset(out) as ds:
            return ds.load()
    want = [("msl", "sfc", None), ("2t", "sfc", None), ("tcwv", "sfc", None), ("mucape", "sfc", None),
            ("sp", "sfc", None), ("w", "pl", 500), ("u", "pl", 250), ("v", "pl", 250)]
    for lev in IFS_PL:
        want += [("q", "pl", lev), ("u", "pl", lev), ("v", "pl", lev), ("t", "pl", lev), ("gh", "pl", lev)]
    try:
        f = _ifs_read(t, 0, want)
        tp = _ifs_read(t - dt.timedelta(hours=6), 6, [("tp", "sfc", None)])[("tp", "sfc", None)]
    except FileNotFoundError:
        return None
    sl = (slice(R0, R1 + 1), slice(C0, C1 + 1))
    g = {k: v[sl] for k, v in f.items()}
    sp = g[("sp", "sfc", None)]
    p = np.array(IFS_PL, dtype="float32") * 100.0
    below = p[:, None, None] > sp[None]                      # 지면 아래 층
    q = np.stack([g[("q", "pl", l)] for l in IFS_PL])
    u = np.stack([g[("u", "pl", l)] for l in IFS_PL])
    v = np.stack([g[("v", "pl", l)] for l in IFS_PL])
    qu, qv = np.where(below, 0, q * u), np.where(below, 0, q * v)
    dp = -np.diff(p)                                         # 아래층부터 위로: 양수
    ivt_u = (0.5 * (qu[:-1] + qu[1:]) * dp[:, None, None]).sum(0) / C.G
    ivt_v = (0.5 * (qv[:-1] + qv[1:]) * dp[:, None, None]).sum(0) / C.G
    t2 = g[("2t", "sfc", None)] - 273.15
    # 지면 아래 층은 지면값으로 채운다(같은 높이라 0°C를 지나는 구간이 생기지 않는다)
    tt = np.where(below, t2[None], np.stack([g[("t", "pl", l)] for l in IFS_PL]) - 273.15)
    zz = np.where(below, orog[sl][None], np.stack([g[("gh", "pl", l)] for l in IFS_PL]))
    frz = _freezing_height(tt, zz, t2, orog[sl])
    fields = {
        "msl": g[("msl", "sfc", None)] / 100.0, "t2m": t2, "tcwv": g[("tcwv", "sfc", None)],
        "ivt_u": ivt_u, "ivt_v": ivt_v, "cape": g[("mucape", "sfc", None)], "frz": frz,
        "z500": g[("gh", "pl", 500)], "t500": g[("t", "pl", 500)] - 273.15, "t700": g[("t", "pl", 700)] - 273.15,
        "t850": g[("t", "pl", 850)] - 273.15, "u850": g[("u", "pl", 850)], "v850": g[("v", "pl", 850)],
        "q850": g[("q", "pl", 850)] * 1000.0, "u250": g[("u", "pl", 250)], "v250": g[("v", "pl", 250)],
        "w500": g[("w", "pl", 500)], "tp6": tp[sl] * 1000.0,
    }
    ds = xr.Dataset({k: (("time", "lat", "lon"), _thin(np.nan_to_num(v, nan=np.nan).astype("float32"))[None])
                     for k, v in fields.items()},
                    coords=dict(time=[np.datetime64(t, "ns")], lat=LAT, lon=LON))
    ds.attrs["source"] = "ECMWF IFS open data, 0 h forecast (tp: +6 h of previous run), 0.25° → 0.5°"
    atomic_to_netcdf(ds, out)
    return ds


def ifs(start: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    """start~end 6시간 간격. 올라온 시각만 받는다."""
    orog_p = ROOT / "ifs" / "orog.npy"
    if not orog_p.exists():
        run = start.replace(hour=0)
        z = _ifs_read(run, 0, [("z", "sfc", None)])[("z", "sfc", None)] / C.G
        orog_p.parent.mkdir(parents=True, exist_ok=True)
        np.save(orog_p, z)
    orog = np.load(orog_p)
    got = []
    t = start
    while t <= end:
        try:
            if ifs_time(t, orog) is not None:
                got.append(t)
        except (FileNotFoundError, KeyError) as e:
            log.warning("IFS %s 건너뜀: %s", t, type(e).__name__)
        t += dt.timedelta(hours=6)
    log.info("IFS 공개 자료 %d개 시각 (%s ~ %s)", len(got), got[0] if got else "-", got[-1] if got else "-")
    return got


# ------------------------------------------------------------------ KMA ASOS
KMA_COLS = {"date": 0, "stn": 1, "ws_ins": 8, "ta": 10, "tx": 11, "tn": 13, "td": 15, "hm": 18, "ps": 26, "ca": 31,
            "ss": 32, "ss_dur": 33, "rn": 38, "rn_dur": 40, "rn_60m": 41, "rn_10m": 43, "sd_new": 47, "sd_max": 49}


def _kma_parse(text: str) -> pd.DataFrame:
    rows = []
    for line in text.splitlines():
        p = line.split()
        if not p or line.lstrip().startswith("#") or not p[0].isdigit() or len(p) <= max(KMA_COLS.values()):
            continue
        rows.append([p[i] for i in KMA_COLS.values()])
    df = pd.DataFrame(rows, columns=list(KMA_COLS))
    df["date"] = pd.to_datetime(df.date, format="%Y%m%d")
    for c in df.columns[1:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in ("rn", "rn_dur", "rn_60m", "rn_10m"):
        df.loc[df[c] < 0, c] = 0.0                 # -9: 무강수
    for c in ("ta", "tx", "tn", "td", "hm", "ps", "ca", "ss", "ss_dur", "ws_ins", "sd_new", "sd_max"):
        df.loc[df[c] <= -9, c] = np.nan
    return df


def kma_history(y0: int = 1973, y1: int | None = None, md0: str = "1115", md1: str = "1231") -> pd.DataFrame | None:
    """과거 해마다 같은 계절(기본 11.15~12.31)의 ASOS 전 지점 일자료(최고·최저기온, 운량, 일조, 신적설 등).

    지점별 극값 순위(같은 날짜 창)에 쓴다. 해 단위 파일로 저장하고 이미 받은 해는 건너뛴다.
    """
    from ..fetch import kma as K
    if K.key_name() is None:
        return None
    y1 = y1 or dt.date.today().year - 1
    d = ROOT / "kma" / "hist"
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for y in range(y0, y1 + 1):
        f = d / f"asos_{y}_{md0}_{md1}.csv"
        if not f.exists():
            try:
                r = K._get({"tm1": f"{y}{md0}", "tm2": f"{y}{md1}", "stn": 0, "help": 0})
            except Exception as e:     # 한 해 실패로 멈추지 않는다 (다시 실행하면 이어받는다)
                log.warning("ASOS %d년 실패: %s", y, type(e).__name__)
                continue
            _kma_parse(r.text).to_csv(f, index=False)
            log.info("ASOS 과거 %d년 받음", y)
        out.append(pd.read_csv(f, parse_dates=["date"]))
    return pd.concat(out, ignore_index=True) if out else None


def kma_daily(start: dt.date, end: dt.date) -> pd.DataFrame | None:
    """사례 기간 ASOS 전 지점 일자료. 끝난 날짜(어제까지)만 저장해 이어받는다."""
    from ..fetch import kma as K
    if K.key_name() is None:
        return None
    out = ROOT / "kma" / f"asos_{start:%Y%m%d}_{end:%Y%m%d}.csv"
    if out.exists():
        return pd.read_csv(out, parse_dates=["date"])
    r = K._get({"tm1": f"{start:%Y%m%d}", "tm2": f"{end:%Y%m%d}", "stn": 0, "help": 0})
    df = _kma_parse(r.text)
    out.parent.mkdir(parents=True, exist_ok=True)
    if end < dt.date.today():
        df.to_csv(out, index=False)
    return df


def kma_stations() -> pd.DataFrame | None:
    """ASOS 지점 위치(위도, 경도, 이름). 받지 못하면 None."""
    from ..fetch import kma as K
    out = ROOT / "kma" / "stations.csv"
    if out.exists():
        return pd.read_csv(out)
    if K.key_name() is None:
        return None
    import requests
    url = f"{C.KMA_HUB}/api/typ01/url/stn_inf.php"
    for k in range(4):
        try:
            r = requests.get(url, timeout=120, params={"inf": "SFC", "stn": "", "tm": dt.date.today().strftime("%Y%m%d0000"),
                                                      "help": 0, "authKey": os.environ[K.key_name()]})
            r.raise_for_status()
            break
        except requests.RequestException as e:
            err = type(e).__name__
    else:
        log.warning("지점 정보 요청 실패 (%s)", err)
        return None
    rows = []
    for line in r.text.splitlines():
        p = line.split()
        if len(p) > 10 and p[0].isdigit():
            try:
                rows.append((int(p[0]), float(p[1]), float(p[2]), p[10]))
            except ValueError:
                continue
    if not rows:
        return None
    df = pd.DataFrame(rows, columns=["stn", "lon", "lat", "name"]).drop_duplicates("stn", keep="last")
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    return df


def kma_snow(start: dt.date, end: dt.date, step_h: int = 3, fetch: bool = True) -> pd.DataFrame | None:
    """기상청 적설 관측망(목측·레이저 적설계, 약 680개 지점)의 적설(cm)을 step_h시간 간격으로 받는다.

    ASOS 일자료의 신적설·최심적설 칸은 관측을 멈춘 지점이 많아 비어 있다. 시각별 파일로 저장하고 이어받는다.
    fetch=False면 내려받지 않고 이미 받은 시각 파일만 읽는다(서버가 느릴 때 분석만 다시 돌리는 용도).
    """
    import requests
    from ..fetch import kma as K
    if fetch and K.key_name() is None:
        return None
    d = ROOT / "kma" / "snow"
    d.mkdir(parents=True, exist_ok=True)
    out = []
    t = dt.datetime.combine(start, dt.time(0))
    t_end = min(dt.datetime.combine(end, dt.time(23)), dt.datetime.now() - dt.timedelta(hours=2))
    while t <= t_end:
        f = d / f"snow_{t:%Y%m%d%H}.csv"
        if fetch and not f.exists():
            r, err = None, None
            for k in range(4):              # 서버가 연결을 자주 끊어 몇 번 다시 시도한다
                try:
                    r = requests.get(f"{C.KMA_HUB}/api/typ01/url/kma_snow1.php", timeout=120,
                                     params={"sd": "tot", "tm": f"{t:%Y%m%d%H}00", "help": 0, "authKey": os.environ[K.key_name()].strip()})
                    r.raise_for_status()
                    break
                except requests.RequestException as e:
                    r, err = None, type(e).__name__
                    time.sleep(5 * (k + 1))
            if r is None:
                log.warning("적설 %s 실패: %s", t, err)
                t += dt.timedelta(hours=step_h)
                continue
            rows = []
            for line in r.text.splitlines():
                if line.startswith("#") or "," not in line:
                    continue
                p = [x.strip() for x in line.split(",")]
                try:
                    rows.append((t, int(p[1]), p[2], float(p[3]), float(p[4]), p[5], float(p[6])))
                except (ValueError, IndexError):
                    continue
            pd.DataFrame(rows, columns=["time", "stn", "name", "lon", "lat", "sp", "sd"]).to_csv(f, index=False)
        if f.exists():
            out.append(pd.read_csv(f, parse_dates=["time"]))
        t += dt.timedelta(hours=step_h)
    if not out:
        return None
    df = pd.concat(out, ignore_index=True)
    df.loc[df.sd < 0, "sd"] = np.nan
    return df
