"""자동 갱신 실행기 (GitHub Actions 주간 워크플로에서 부른다).

    python -m src.daily            # 새 ERA5 날짜가 있을 때만 돌린다
    python -m src.daily --force    # 새 날짜가 없어도 다시 돌린다

순서:
1. Google ARCO-ERA5에서 모든 항목이 올라온 가장 최근 날짜(완결일)를 찾는다. 대시보드(site/data/meta.json)의
   자료 끝 날짜와 같으면 할 일이 없어 끝낸다. 끝 날짜를 완결일로 고정하므로, 하루씩 CDS에 보충 요청을 넣는
   느린 경로는 타지 않는다.
2. 자료 수집·병합(fetch.run)을 별도 프로세스로 돌린다. 러너는 매번 새로 뜨므로 WeatherBench2 과거 자료는
   실행마다 다시 받고, ARCO 일파일·평년값·KMA 등 바뀌지 않는 자료는 Actions 캐시에서 이어받는다.
3. 병합이 끝나면 WeatherBench2 원본(약 19 GB)은 더 쓰지 않으므로 지워 디스크를 비운다.
4. 지수 → 진단 → 기여도 → 강제인자 → 보고서 → 사이트 자료를 다시 만든다.

GITHUB_OUTPUT이 있으면 updated(true/false)와 data_end를 적어 다음 단계(커밋·배포)가 쓰게 한다.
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


def site_data_end() -> dt.date | None:
    p = C.ROOT / "site" / "data" / "meta.json"
    if not p.exists():
        return None
    return dt.date.fromisoformat(json.loads(p.read_text())["data_end"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="새 날짜가 없어도 다시 계산한다")
    args = ap.parse_args()

    from .fetch import arco_raw
    latest = arco_raw.latest_complete_date()
    current = site_data_end()
    log.info("ERA5 완결일 %s, 대시보드 자료 끝 %s", latest, current)
    if current and latest <= current and not args.force:
        log.info("새 날짜가 없어 끝낸다")
        _output(updated="false", data_end=str(current))
        return

    # 병합은 1979년부터의 장을 모두 메모리에 올리므로 별도 프로세스로 돌린다 (run._fetch_subprocess와 같은 이유)
    subprocess.run([sys.executable, "-c",
                    f"import datetime as dt; from src import fetch; fetch.run(dt.date.fromisoformat('{latest}'))"],
                   cwd=C.ROOT, check=True)
    end = dt.date.fromisoformat(json.loads((C.OUT / "fetch_status.json").read_text())["자료 끝 날짜"])
    wb2 = C.DATA / "wb2"
    if os.environ.get("GITHUB_ACTIONS") and wb2.exists():
        shutil.rmtree(wb2)
        log.info("병합이 끝나 WeatherBench2 원본을 지웠다")

    subprocess.run([sys.executable, "-m", "src.run", "--skip-fetch", "--end", str(end)], cwd=C.ROOT, check=True)
    _output(updated="true", data_end=str(end))


if __name__ == "__main__":
    main()
