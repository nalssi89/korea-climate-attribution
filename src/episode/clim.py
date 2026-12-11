"""사례 분석용 평년값.

- 파이프라인 1.5° 일별 평년(common.field_clim): 해면기압, 500 hPa 고도, 850 hPa 기온·바람·비습, 250 hPa 동서풍, 2 m 기온, 해수면온도, 강수
- WeatherBench2 일평균(1991~2020, 11월 15일~1월 10일): 가강수량, 500·700 hPa 기온. 평균과 표준편차를 날짜별로 만든다.
  파이프라인에 없는 변수라 이 모듈에서 따로 받는다(이미 받은 파일은 건너뜀).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import xarray as xr

from .. import config as C
from ..common import _doy366, atomic_to_netcdf, field_clim, get_logger
from . import LAT, LON

log = get_logger("episode.clim")
WB2_OUT = C.DATA / "episode" / "clim_wb2.nc"

# 사례 변수 -> (파이프라인 장 이름, 단위 변환)
PIPE = {"msl": ("msl", lambda a: a), "z500": ("z500", lambda a: a), "t850": ("t850", lambda a: a - 273.15),
        "u850": ("u850", lambda a: a), "v850": ("v850", lambda a: a), "q850": ("q850", lambda a: a * 1000.0),
        "u250": ("u250", lambda a: a), "t2m": ("t2m", lambda a: a - 273.15), "sst": ("sst", lambda a: a - 273.15),
        "tp": ("tp_nh", lambda a: a)}


def pipe_clim(name: str, times) -> xr.DataArray:
    """날짜별 평년값을 사례 격자(0.5°)로 선형 보간해 돌려준다. 파이프라인 격자 밖(남반구 등)은 nan."""
    src, f = PIPE[name]
    cl = field_clim(src)
    if "lat_sst" in cl.dims:
        cl = cl.rename(lat_sst="lat")
    doy = np.unique(_doy366(pd.DatetimeIndex(times)))
    sub = f(cl.sel(doy=doy)).sortby("lat")
    out = sub.interp(lat=np.sort(LAT), lon=LON).sortby("lat", ascending=False)
    return out


def wb2_clim() -> xr.Dataset:
    """가강수량, 500·700 hPa 기온의 날짜별 평균·표준편차(1991~2020). 1.5° 격자, 사례 영역."""
    if WB2_OUT.exists():
        return xr.open_dataset(WB2_OUT).load()
    ds = xr.open_zarr(C.WB2_DAILY, storage_options=dict(token="anon"), chunks=None)    # 반드시 chunks=None
    lat_sl = slice(LAT[-1] - 1.5, LAT[0] + 1.5)
    lon_sl = slice(LON[0] - 1.5, LON[-1] + 1.5)
    parts = []
    for y in range(C.CLIM[0], C.CLIM[1] + 1):
        tsl = slice(f"{y}-11-15", f"{y + 1}-01-10")
        tcwv = ds["total_column_water_vapour"].sel(time=tsl, latitude=lat_sl, longitude=lon_sl).load()
        tt = ds["temperature"].sel(time=tsl, level=[500, 700], latitude=lat_sl, longitude=lon_sl).load()
        parts.append(xr.Dataset({"tcwv": tcwv, "t500": tt.sel(level=500, drop=True) - 273.15,
                                 "t700": tt.sel(level=700, drop=True) - 273.15}))
        log.info("WB2 평년 자료 %d년", y)
    allv = xr.concat(parts, "time").rename(latitude="lat", longitude="lon")
    allv["lr"] = lapse_rate(allv["t700"], allv["t500"])
    doy = xr.DataArray(_doy366(allv.time.values), dims="time", name="doy")
    # 날짜별 평균·표준편차: 앞뒤 7일(15일 창)을 함께 써서 표본을 늘린다
    out = {}
    for v in ("tcwv", "t500", "t700", "lr"):
        mean, sd = [], []
        days = np.unique(doy.values)
        for d in days:
            dd = (doy.values - d + 183) % 366 - 183
            sel = allv[v].isel(time=np.abs(dd) <= 7)
            mean.append(sel.mean("time"))
            sd.append(sel.std("time"))
        out[f"{v}_mean"] = xr.concat(mean, "doy").assign_coords(doy=days)
        out[f"{v}_sd"] = xr.concat(sd, "doy").assign_coords(doy=days)
    res = xr.Dataset(out)
    atomic_to_netcdf(res, WB2_OUT)
    return res


def lapse_rate(t700: xr.DataArray, t500: xr.DataArray) -> xr.DataArray:
    """700~500 hPa 기온감률(°C/km). 두께는 층평균 기온으로 측고 공식(건조)을 쓴다."""
    tm = (t700 + t500) / 2 + 273.15
    dz = 287.05 * tm / C.G * np.log(700.0 / 500.0)
    return (t700 - t500) / dz * 1000.0


def wb2_at(clim: xr.Dataset, var: str, times) -> tuple[xr.DataArray, xr.DataArray]:
    """사례 시각에 맞춘 평균·표준편차(사례 격자로 보간)."""
    doy = xr.DataArray(_doy366(pd.DatetimeIndex(times)), dims="time")
    m = clim[f"{var}_mean"].sel(doy=doy).drop_vars("doy").assign_coords(time=times)
    s = clim[f"{var}_sd"].sel(doy=doy).drop_vars("doy").assign_coords(time=times)
    tgt = dict(lat=np.sort(LAT), lon=LON)
    m = m.sortby("lat").interp(**tgt).sortby("lat", ascending=False)
    s = s.sortby("lat").interp(**tgt).sortby("lat", ascending=False)
    return m.transpose("time", "lat", "lon"), s.transpose("time", "lat", "lon")
