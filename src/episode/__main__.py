"""사례 분석 실행.

    python -m src.episode --start 2026-12-01 --end 2026-12-10
    python -m src.episode --start 2026-12-01 --end 2026-12-10 --skip-fetch

파이프라인(python -m src.run)이 먼저 돌아 있어야 한다: 평년값(data/clim), 지수(outputs/indices_daily.csv),
강제인자(outputs/forcing_daily.csv), ASOS 연 단위 파일(data/kma)을 쓴다.
"""
from __future__ import annotations

import argparse
import datetime as dt

import pandas as pd

from ..common import get_logger

log = get_logger("episode")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", type=dt.date.fromisoformat, required=True, help="사례 시작 날짜(KST 기준 관측 창)")
    ap.add_argument("--end", type=dt.date.fromisoformat, required=True, help="사례 끝 날짜")
    ap.add_argument("--lead", type=int, default=5, help="장(場) 자료를 시작 날짜보다 며칠 앞부터 볼지")
    ap.add_argument("--skip-fetch", action="store_true")
    a = ap.parse_args()
    if not a.skip_fetch:
        from . import fetch as F
        F.era5(a.start - dt.timedelta(days=a.lead), a.end)
        F.ifs(dt.datetime.combine(a.start - dt.timedelta(days=a.lead), dt.time(0)), dt.datetime.combine(a.end, dt.time(18)))
        F.kma_daily(a.start - dt.timedelta(days=a.lead), a.end)
        F.kma_stations()
    from . import analyze, export
    from .export import HAIL_TIMES
    res = analyze.run(a.start, a.end, HAIL_TIMES)
    export.run(res, pd.Timestamp(a.start - dt.timedelta(days=1)))


if __name__ == "__main__":
    main()
