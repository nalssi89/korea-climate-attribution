"""여러 단계에서 같이 쓰는 도구: 로그, 격자 변환, 평년값, 영역 평균, 그림 설정."""
from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from . import config as C


def get_logger(name: str) -> logging.Logger:
    log = logging.getLogger(name)
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                            format="%(asctime)s %(name)s | %(message)s", datefmt="%H:%M:%S")
    return log


def has_key(name: str) -> bool:
    """환경변수 존재 여부만 본다. 값은 어디에도 출력하지 않는다."""
    return bool(os.environ.get(name, "").strip())


def key(name: str) -> str:
    """키 값. 저장소 Secrets 등에 붙여 넣을 때 섞인 앞뒤 공백·줄바꿈을 없앤다(헤더에 들어가면 InvalidHeader가 난다)."""
    return os.environ[name].strip()


_NC_LOCK = threading.Lock()


def atomic_to_netcdf(ds: xr.Dataset, path: Path) -> None:
    """.part 임시 파일에 쓰고 끝나면 이름을 바꾼다 (중단돼도 반쪽 파일이 남지 않게)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    with _NC_LOCK:      # HDF5 라이브러리는 스레드에서 동시에 쓰면 죽는다
        ds.to_netcdf(tmp)
    tmp.rename(path)


# ------------------------------------------------------------------ 격자 변환
def box_weights_lat(lat_src: np.ndarray, lat_tgt: np.ndarray, half: float = 0.75) -> np.ndarray:
    """0.25° 위도 → 1.5° 위도 상자 평균 가중치 (cos 위도 가중, 상자 끝 점은 절반)."""
    w = np.zeros((lat_tgt.size, lat_src.size))
    for i, lt in enumerate(lat_tgt):
        d = np.abs(lat_src - lt)
        k = np.where(d <= half + 1e-6, 1.0, 0.0)
        k[np.abs(d - half) < 1e-6] = 0.5
        k = k * np.cos(np.deg2rad(np.clip(lat_src, -89.875, 89.875)))
        w[i] = k / k.sum()
    return w


def box_weights_lon(lon_src: np.ndarray, lon_tgt: np.ndarray, half: float = 0.75) -> np.ndarray:
    w = np.zeros((lon_tgt.size, lon_src.size))
    for i, ln in enumerate(lon_tgt):
        d = np.abs((lon_src - ln + 180.0) % 360.0 - 180.0)
        k = np.where(d <= half + 1e-6, 1.0, 0.0)
        k[np.abs(d - half) < 1e-6] = 0.5
        w[i] = k / k.sum()
    return w


def box_regrid(a: np.ndarray, wlat: np.ndarray, wlon: np.ndarray) -> np.ndarray:
    """(…, 위도, 경도) 배열을 상자 평균한다. NaN은 빼고 평균한다 (해수면온도, 해빙)."""
    a = np.asarray(a, dtype="float64")
    bad = np.isnan(a)
    if bad.any():
        num = wlat @ np.where(bad, 0.0, a) @ wlon.T
        den = wlat @ (~bad).astype("float64") @ wlon.T
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(den > 1e-6, num / den, np.nan).astype("float32")
    return (wlat @ a @ wlon.T).astype("float32")


# ------------------------------------------------------------------ 영역 평균
def lon_mask(lon: np.ndarray, west: float, east: float) -> np.ndarray:
    """west에서 동쪽으로 east까지의 경도(날짜변경선·0°를 넘어도 된다). 폭이 360° 이상이면 온 경도다.

    (0, 360)을 360으로 나눈 나머지로만 보면 0~0°가 되어 0° 한 줄만 남으므로 먼저 가린다.
    """
    if east - west >= 360:
        return np.ones(np.shape(lon), dtype=bool)
    west, east = west % 360, east % 360
    return (lon >= west) & (lon <= east) if west <= east else (lon >= west) | (lon <= east)


def area_mean(da: xr.DataArray, region, weights: xr.DataArray | None = None) -> xr.DataArray:
    """cos 위도 가중 영역 평균. region = (남, 북, 서, 동). NaN 격자는 뺀다."""
    s, n, w, e = region
    sub = da.sel(lat=slice(s, n)).isel(lon=lon_mask(da.lon.values, w, e))
    wgt = np.cos(np.deg2rad(sub.lat)) * xr.ones_like(sub.lon)
    if weights is not None:
        wgt = wgt * weights.sel(lat=sub.lat, lon=sub.lon)
    return sub.weighted(wgt.fillna(0)).mean(("lat", "lon"))


# ------------------------------------------------------------------ 평년값과 편차
def _harmonic_smooth(clim: np.ndarray, nharm: int = 4) -> np.ndarray:
    """일별 평년값(366일)을 연주기의 앞쪽 조화성분만 남겨 매끄럽게 한다."""
    f = np.fft.rfft(clim, axis=0)
    f[nharm + 1:] = 0
    return np.fft.irfft(f, n=clim.shape[0], axis=0)


def daily_clim(da: xr.DataArray, years=C.CLIM, nharm: int = 4) -> xr.DataArray:
    """평년 기간의 일별 평년값 (dayofyear 1~366, 조화 평활)."""
    sub = da.sel(time=slice(f"{years[0]}-01-01", f"{years[1]}-12-31"))
    doy = _doy366(sub.time)
    g = sub.groupby(xr.DataArray(doy, dims="time", name="doy")).mean("time")
    g = g.reindex(doy=np.arange(1, 367)).interpolate_na("doy", fill_value="extrapolate") \
        if g.doy.size < 366 else g
    sm = _harmonic_smooth(g.values.astype("float64"), nharm)
    return g.copy(data=sm.astype("float32"))


def _doy366(time) -> np.ndarray:
    """윤년 여부와 무관하게 같은 달·일이 같은 번호가 되는 날짜 번호 (2월 29일 = 60)."""
    t = pd.DatetimeIndex(np.asarray(time))
    table = pd.date_range("2000-01-01", "2000-12-31")
    lut = np.zeros((13, 32), dtype=int)
    lut[table.month, table.day] = table.dayofyear
    return lut[t.month, t.day]


def anomaly(da: xr.DataArray, clim: xr.DataArray) -> xr.DataArray:
    doy = xr.DataArray(_doy366(da.time), dims="time")
    return (da - clim.sel(doy=doy)).drop_vars("doy")


def standardize(s: pd.Series, years=C.CLIM) -> pd.Series:
    base = s[f"{years[0]}":f"{years[1]}"]
    return (s - base.mean()) / base.std()


def detrend_by_month(s: pd.Series, end_year: int | None = None) -> pd.Series:
    """달마다 따로 구한 선형 추세(연도에 대한)를 일별 편차에서 뺀다."""
    out = s.copy()
    for m in range(1, 13):
        sel = s.index.month == m
        mon = s[sel].groupby(s.index[sel].year).mean().dropna()
        if end_year:
            mon = mon[mon.index <= end_year]
        b, a = np.polyfit(mon.index.values, mon.values, 1)
        out[sel] = s[sel] - (a + b * s.index[sel].year)
    return out


# ------------------------------------------------------------------ 자료 읽기
def open_field(name: str) -> xr.DataArray:
    """1979년부터 최근까지 이어 붙인 일별 1.5° 장 (fetch.merge가 만든 파일)."""
    return xr.open_dataarray(C.DATA / "merged" / f"{name}.nc")


def ea_crop(da: xr.DataArray) -> xr.DataArray:
    """동아시아 분석 영역(C.EA_LAT, C.EA_LON)만 자른다. 북반구로 저장한 2 m 기온을 예전 동아시아 지수와 같게 쓰려고 둔다."""
    return da.sel(lat=slice(*C.EA_LAT), lon=slice(*C.EA_LON))


def load_indices() -> pd.DataFrame:
    return pd.read_csv(C.OUT / "indices_daily.csv", index_col=0, parse_dates=True)


# ------------------------------------------------------------------ 그림
def setup_plot():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    try:
        import koreanize_matplotlib  # noqa: F401  (나눔고딕 등록)
    except ImportError:
        get_logger("plot").warning("koreanize-matplotlib가 없어 한글이 깨질 수 있다")
    plt.rcParams.update({"axes.unicode_minus": False, "figure.dpi": 110, "savefig.dpi": 130,
                         "axes.grid": True, "grid.alpha": 0.3, "axes.spines.top": False,
                         "axes.spines.right": False})
    return plt


def savefig(fig, name: str) -> Path:
    import matplotlib.pyplot as plt
    p = C.REPORTS / "figures" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(p, bbox_inches="tight")
    plt.close(fig)
    return p


# ------------------------------------------------------------------ 시계열 평년값, 장 평년값 캐시
def series_clim(s: pd.Series, years=C.CLIM, nharm: int = 4) -> pd.Series:
    """일별 시계열의 평년값을 같은 날짜 색인으로 돌려준다."""
    base = s[f"{years[0]}":f"{years[1]}"]
    g = base.groupby(_doy366(base.index)).mean().reindex(np.arange(1, 367)).interpolate(limit_direction="both")
    sm = _harmonic_smooth(g.values.astype("float64"), nharm)
    return pd.Series(sm[_doy366(s.index) - 1], index=s.index)


def series_anom(s: pd.Series, **kw) -> pd.Series:
    return s - series_clim(s, **kw)


def series_std_anom(s: pd.Series, years=C.CLIM, nharm: int = 4) -> pd.Series:
    """일별 시계열의 표준화 편차: 평년 편차를 날짜별 표준편차(평년 기간, 로그 분산을 조화 평활)로 나눈다.

    계절에 따라 변동 폭이 크게 다른 양(예: 100 hPa 에디 열속)을 한 해 내내 같은 눈금(σ)으로 보려고 쓴다.
    """
    a = series_anom(s, years=years, nharm=nharm)
    base = a[f"{years[0]}":f"{years[1]}"]
    var = (base ** 2).groupby(_doy366(base.index)).mean().reindex(np.arange(1, 367)).interpolate(limit_direction="both")
    sd = np.sqrt(np.exp(_harmonic_smooth(np.log(np.maximum(var.values.astype("float64"), 1e-12)), nharm)))
    return a / sd[_doy366(a.index) - 1]


def field_clim(name: str) -> xr.DataArray:
    """장의 일별 평년값(1991~2020). 한 번 계산하면 data/clim에 저장해 다시 쓴다."""
    p = C.DATA / "clim" / f"{name}.nc"
    if p.exists():
        cl = xr.open_dataarray(p).load()
        with open_field(name) as f:     # 예전 영역(동아시아만 받던 t2m)으로 만든 평년값이면 다시 만든다
            same = cl.lat.size == f.lat.size and cl.lon.size == f.lon.size
        if same:
            return cl
    da = open_field(name).sel(time=slice(f"{C.CLIM[0]}-01-01", f"{C.CLIM[1]}-12-31")).load()
    cl = daily_clim(da).rename(name)
    atomic_to_netcdf(cl.to_dataset(), p)
    return cl


def monthly_to_daily_clim(monthly: xr.DataArray, times, years=C.CLIM) -> xr.DataArray:
    """월평균 자료로 날짜별 평년값을 만든다.

    평년 기간의 달별 평균(12개)을 각 달의 가운데 날(평년 365일 기준, 1월이면 1월 16일 0시)에 두고,
    그 사이를 선형으로 순환 보간한다(12월 가운데 ↔ 다음 해 1월 가운데). 날짜 위치는 그해 길이(365/366일)로 나눈 비율로 맞춘다.
    한계: 선형 보간은 달 평균을 보존하지 않아, 계절 극값 무렵(1월, 7월)의 평년이 실제보다 덜 극단적이다.
    """
    base = monthly.sel(time=slice(f"{years[0]}-01-01", f"{years[1]}-12-31"))
    mclim = base.groupby("time.month").mean("time").sel(month=np.arange(1, 13))
    ndays = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31], dtype=float)
    mid = (np.cumsum(ndays) - ndays / 2) / 365.0                          # 달 가운데의 해 안 위치(0~1)
    anchors = np.concatenate([[mid[-1] - 1.0], mid, [mid[0] + 1.0]])     # 앞뒤로 12월·1월을 붙여 순환
    vals = np.concatenate([mclim.values[-1:], mclim.values, mclim.values[:1]], axis=0)
    t = pd.DatetimeIndex(times)
    ylen = np.where(t.is_leap_year, 366.0, 365.0)
    f = (t.dayofyear.values - 1 + 0.5) / ylen                             # 그날 정오의 해 안 위치
    i = np.searchsorted(anchors, f, side="right") - 1
    w = ((f - anchors[i]) / (anchors[i + 1] - anchors[i]))[:, None, None]
    out = (1 - w) * vals[i] + w * vals[i + 1]
    return xr.DataArray(out.astype("float32"), dims=("time",) + mclim.dims[1:],
                        coords={"time": t, **{d: mclim[d].values for d in mclim.dims[1:]}}, name=monthly.name)


def skt_clim(times) -> xr.DataArray | None:
    """지표기온(skin temperature) 날짜별 평년값(K). WeatherBench2에 일평균이 없어 CDS 월평균(1991~2020)을 보간한다.

    월평균 파일(fetch.cds_monthly)이 없으면 None.
    """
    p = C.DATA / "cds" / "monthly_skt_stl1.nc"
    if not p.exists():
        return None
    with xr.open_dataset(p) as ds:
        m = ds["skt"].load()
    m = m.assign_coords(lat=np.round(m.lat.values, 6), lon=np.round(m.lon.values, 6))
    return monthly_to_daily_clim(m, times)


def window_anom(name: str, start, end) -> xr.DataArray:
    """기간 평균 편차장."""
    da = open_field(name).sel(time=slice(str(start), str(end))).load()
    return anomaly(da, field_clim(name)).mean("time")


# ------------------------------------------------------------------ 색, 기간 도구
INK, INK2, GRIDC = "#191919", "#666666", "#e7e7e7"
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = (
    "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
WARM, COOL = "#dc3c3d", "#257de0"       # 양(+)/음(-) 편차


def diverging_cmap():
    """파랑-회색-빨강 발산 색상표 (가운데는 무채색)."""
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list(
        "bgr", ["#0e3d7e", "#2370cd", "#84b9f3", "#cce3fd", "#efefef", "#f8cfc4", "#ee8a70", "#dc3c3d", "#8c1c1d"], N=256)


def shifted_window(start: pd.Timestamp, end: pd.Timestamp, year_shift: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    """같은 달·일의 다른 해 기간 (끝 날짜를 옮기고 길이를 유지한다)."""
    e = end - pd.DateOffset(years=-year_shift) if year_shift else end
    return e - (end - start), e


def same_season_windows(s: pd.Series, start: pd.Timestamp, end: pd.Timestamp) -> pd.Series:
    """해마다 같은 기간의 평균값 (색인은 끝 날짜의 연도). 순위·백분위 계산에 쓴다."""
    out = {}
    for y in range(s.index[0].year, end.year + 1):
        a, b = shifted_window(start, end, y - end.year)
        seg = s[a:b]
        if a >= s.index[0] and len(seg) == (end - start).days + 1 and seg.notna().all():
            out[b.year] = seg.mean()
    return pd.Series(out)
