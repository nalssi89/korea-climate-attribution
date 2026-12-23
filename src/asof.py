"""과거 기준일의 대시보드 결과를 만든다: "그날까지의 자료로 봤다면" 나오는 지수, 기여도, 사건 판정.

    python -m src.asof --from 2026-11-01     # 그날부터 최신 기준일 앞까지, 없거나 확정 전인 기준일
    python -m src.asof                       # 목록에 있는 기준일 가운데 ERA5로 확정할 수 있게 된 것과 빠진 날

    python -m src.asof --forcing-only        # 강제인자 정의를 고쳤을 때: 모든 기준일의 forcing.json만 다시 쓴다

- 최신 실행(src.run)이 만든 일별 지수를 기준일까지 자르고, 사건(블로킹, SSW)은 자른 시계열에서 다시 탐지한다.
  지수의 평년과 원격상관 패턴은 1991~2020년(1979~2020년)에서 정해 두므로 기준일에 따라 달라지지 않는다.
- 자료는 지금 확보한 가장 좋은 것(ERA5, 없으면 IFS)을 쓴다. 그날 실제로 게시했던 화면의 사본이 아니다.
- 기준일마다 별도 프로세스와 별도 작업 폴더(data/asof_work)를 써서 최신 산출물(outputs/)을 건드리지 않는다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import xarray as xr

from . import config as C
from .common import atomic_to_netcdf, get_logger

log = get_logger("asof")


def _prepare(end: pd.Timestamp) -> pd.DataFrame:
    """최신 산출물(ROOT/outputs, data/derived)을 기준일까지 잘라 작업 폴더에 둔다."""
    from .indices import blocking, enso, strat
    src = C.ROOT / "outputs"
    for d in (C.OUT, C.DERIVED, C.REPORTS):
        d.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(src / "indices_daily.csv", index_col=0, parse_dates=True)[:end]
    assert df.index[-1] == end, f"지수가 기준일 {end.date()}까지 없다"
    df.to_csv(C.OUT / "indices_daily.csv")
    pd.read_csv(src / "forcing_daily.csv", index_col=0, parse_dates=True)[:end].to_csv(C.OUT / "forcing_daily.csv")
    blocking.find_events(df["blocked"], df["ural"]).to_csv(C.OUT / "events_ural_blocking.csv", index=False)
    strat.detect_ssw(df["u1060"]).to_csv(C.OUT / "events_ssw.csv", index=False)
    enso.monthly_table(df["nino34"]).to_csv(C.OUT / "oni_monthly.csv")
    shutil.copy(src / "teleconnection_modes.json", C.OUT)
    with xr.open_dataset(C.DATA / "derived" / "pch.nc") as p:
        atomic_to_netcdf(p.sel(time=slice(None, end)).load(), C.DERIVED / "pch.nc")
    return df


def one_forcing(end: pd.Timestamp) -> None:
    """강제인자 영역(forcing.json)만 다시 계산한다. 나머지 파일은 그대로 둔다."""
    assert C.IS_ASOF
    from . import export, forcing
    _prepare(end)
    forcing.run(end)
    export._dump(export.forcing_file(), export.DATA / "asof" / str(end.date()) / "forcing.json")


def one(end: pd.Timestamp) -> None:
    """작업 폴더가 정해진 자식 프로세스에서 기준일 하나를 계산한다."""
    assert C.IS_ASOF
    from . import attribute, export, forcing
    from .diagnose import ssw
    df = _prepare(end)
    case = ssw.analyze(df, end, np.random.default_rng(C.SEED))
    res, r2 = attribute.run_periods(df, end, np.random.default_rng(C.SEED), export.reusable(df))
    forcing.run(end)
    export.run(end, res, r2, case, df)


def _spawn(d: dt.date, forcing_only: bool = False) -> bool:
    work = C.DATA / "asof_work" / str(d)
    shutil.rmtree(work, ignore_errors=True)
    env = os.environ | {"KCA_ASOF_DIR": str(work), "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    r = subprocess.run([sys.executable, "-W", "ignore", "-m", "src.asof", "--one", str(d)]
                       + ["--forcing-only"] * forcing_only, cwd=C.ROOT, env=env,
                       capture_output=True, text=True)
    shutil.rmtree(work, ignore_errors=True)
    if r.returncode:
        log.warning("기준일 %s 실패:\n%s", d, (r.stdout + r.stderr)[-1500:])
    return r.returncode == 0


def stale(first: dt.date | None = None) -> list[dt.date]:
    """다시 만들 기준일: 빠진 날, 그리고 IFS로 만들었는데 이제 ERA5가 그날까지 나온 날."""
    from . import export
    from .fetch import merge
    ix = export.read_index()
    era5 = merge.source().get("era5_end") or ix["latest"]
    start = first or dt.date.fromisoformat(min(ix["dates"]))
    keep = dt.date.fromisoformat(ix["latest"]) - dt.timedelta(days=C.ASOF_KEEP - 1)
    out = []
    for t in pd.date_range(max(start, keep), ix["latest"], inclusive="left"):
        e = ix["dates"].get(str(t.date()))
        if e is None or (not e["final"] and str(t.date()) <= era5):
            out.append(t.date())
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="first", type=dt.date.fromisoformat, default=None, help="이 날부터 채운다")
    ap.add_argument("--dates", type=dt.date.fromisoformat, nargs="*", help="이 기준일만 다시 만든다")
    ap.add_argument("--forcing-only", action="store_true", help="강제인자 영역만 다시 만든다(기본: 목록의 모든 기준일)")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--one", type=dt.date.fromisoformat, default=None, help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.one:
        (one_forcing if args.forcing_only else one)(pd.Timestamp(args.one))
        return
    from . import export
    if args.forcing_only:
        todo = args.dates or [dt.date.fromisoformat(d) for d in export.read_index()["dates"]]
        with ThreadPoolExecutor(args.workers) as ex:
            ok = list(ex.map(lambda d: _spawn(d, True), todo))
        log.info("강제인자만 다시 계산: 기준일 %d/%d개 완료", sum(ok), len(ok))
        sys.exit(0 if all(ok) else 1)
    todo = args.dates or stale(args.first)
    if not todo:
        log.info("다시 만들 기준일이 없다")
        return
    log.info("기준일 %d개 계산: %s ~ %s", len(todo), min(todo), max(todo))
    # 늦은 날부터: 완결된 반순·주·월을 먼저 만들어 두면 이른 기준일이 그대로 쓴다
    with ThreadPoolExecutor(args.workers) as ex:
        ok = list(ex.map(_spawn, sorted(todo, reverse=True)))
    latest = export.read_index()["latest"]
    export.finish(min(todo + [dt.date.fromisoformat(latest)]), latest)
    log.info("기준일 %d/%d개 완료", sum(ok), len(ok))
    if not all(ok):
        sys.exit(1)


if __name__ == "__main__":
    main()
