"""자동 갱신 실행기 (GitHub Actions 매일 워크플로에서 부른다).

    python -m src.daily            # 새 날짜(IFS)나 새 ERA5가 있을 때만 돌린다
    python -m src.daily --force    # 바뀐 것이 없어도 다시 돌린다

순서:
1. Google ARCO-ERA5의 완결일과, 그 뒤로 이어서 받을 수 있는 IFS 분석장의 마지막 날(보통 어제)을 찾는다.
   대시보드(site/data/index.json)의 최신 기준일·ERA5 끝과 둘 다 같으면 할 일이 없어 끝낸다.
2. 자료 수집·병합(fetch.run)을 별도 프로세스로 돌린다. 러너는 매번 새로 뜨므로 WeatherBench2 과거 자료는
   실행마다 다시 받고, ARCO·IFS 일파일·평년값·KMA 등 바뀌지 않는 자료는 Actions 캐시에서 이어받는다.
3. 병합이 끝나면 WeatherBench2 원본(약 19 GB)은 더 쓰지 않으므로 지워 디스크를 비운다.
4. 지수 → 진단 → 기여도 → 강제인자 → 보고서 → 최신 기준일의 사이트 자료를 만든다.
5. IFS로 만들었던 과거 기준일 가운데 ERA5가 그날까지 나온 것, 실행이 빠져 비어 있는 기준일을 다시 계산한다(src.asof).

GITHUB_OUTPUT이 있으면 updated(true/false), data_end, era5_end를 적어 다음 단계(커밋·배포)가 쓰게 한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys

from . import config as C
from .common import get_logger

log = get_logger("daily")


def _output(**kw) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            for k, v in kw.items():
                f.write(f"{k}={v}\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="바뀐 것이 없어도 다시 계산한다")
    args = ap.parse_args()

    from . import export
    from .fetch import arco_raw, ifs
    era5 = arco_raw.latest_complete_date()
    try:
        latest = ifs.latest_available(era5)
    except Exception as e:              # IFS 저장소가 막혀도 ERA5만으로 돈다
        log.warning("IFS 저장소를 확인하지 못했다: %r", e)
        latest = era5
    ix = export.read_index()
    log.info("ERA5 완결일 %s, IFS로 채울 끝 %s, 대시보드 최신 기준일 %s(ERA5 %s)", era5, latest, ix.get("latest"), ix.get("era5_end"))
    if ix and str(latest) <= ix["latest"] and str(era5) <= ix["era5_end"] and not args.force:
        log.info("새 자료가 없어 끝낸다")
        _output(updated="false", data_end=ix["latest"], era5_end=ix["era5_end"])
        return

    # 병합은 1979년부터의 장을 모두 메모리에 올리므로 별도 프로세스로 돌린다 (run._fetch_subprocess와 같은 이유)
    subprocess.run([sys.executable, "-c",
                    f"import datetime as dt; from src import fetch; fetch.run(dt.date.fromisoformat('{latest}'))"],
                   cwd=C.ROOT, check=True)
    st = json.loads((C.OUT / "fetch_status.json").read_text())
    end = dt.date.fromisoformat(st["자료 끝 날짜"])
    wb2 = C.DATA / "wb2"
    if os.environ.get("GITHUB_ACTIONS") and wb2.exists():
        shutil.rmtree(wb2)
        log.info("병합이 끝나 WeatherBench2 원본을 지웠다")

    subprocess.run([sys.executable, "-m", "src.run", "--skip-fetch", "--end", str(end)], cwd=C.ROOT, check=True)
    # 과거 기준일 몇 개가 실패해도 최신 결과는 게시한다. 실패한 기준일은 다음 실행이 다시 시도한다
    r = subprocess.run([sys.executable, "-m", "src.asof"], cwd=C.ROOT)
    if r.returncode:
        log.warning("다시 계산하지 못한 과거 기준일이 있다")
    _output(updated="true", data_end=str(end), era5_end=st["ERA5 끝 날짜"])


if __name__ == "__main__":
    main()
