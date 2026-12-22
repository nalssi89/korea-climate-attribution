# 자동 갱신과 GitHub 작업

## 매일 자동 갱신 (`.github/workflows/daily-update.yml`, `src/daily.py`)
- 매일 09:41 KST(cron `41 0 * * *`). 전날 18 UTC IFS의 +6h 예보가 00:28~00:30 UTC에 올라와야 어제 하루가 완성된다. 예약 실행은 3시간까지 늦은 적이 있다.
- 흐름: ERA5 완결일·IFS 끝 확인 → `site/data/index.json`의 `latest`·`era5_end`와 같으면 종료 → 수집·병합(별도 프로세스) → WB2 원본 삭제 → `src.run --skip-fetch --end` → `src.asof`(ERA5가 나온 과거 기준일 확정, 빠진 날 보충) → `site/data/` 커밋(`outputs/`는 월요일·force만) → `pages.yml`을 `workflow_call`로 불러 배포.
- 원자료는 러너 `/mnt/kca-data`(`KCA_DATA_DIR`), 바뀌지 않는 자료(ARCO·IFS 일파일·평년·KMA·CDS·static·noaa·derived)는 `actions/cache`(restore/save 분리, 실패해도 save). WB2 19 GB는 캐시 한도(10 GB)를 넘어 매번 새로 받는다. 7일 넘게 안 쓰인 캐시는 지워질 수 있다.
- 보고서 HTML·그림은 실행마다 수 MB라 자동 커밋에서 뺀다(저장소 비대화 방지).
- 키는 저장소 Secrets `CDSAPI_KEY`, `KMA_AUTHKEY`. 없으면 해당 경로만 건너뛴다. 로그의 "사전 점검" 줄에 키별 "있음/없음"이 찍힌다(값은 안 찍힘).
- GitHub의 `GITHUB_TOKEN` push는 다른 워크플로를 트리거하지 않는다 → 배포는 같은 실행에서 `uses: ./.github/workflows/pages.yml`로 부르고, `pages.yml`의 checkout은 `ref: main`.

## Claude Code 원격 세션에서의 제약 (겪은 것)
- `gh`는 REST(`gh api`)만 된다. PR 생성: `POST repos/{o}/{r}/pulls`, 병합: `PUT .../pulls/{n}/merge`.
- Release 생성, workflow_dispatch, Actions secrets 조회, 진행 중 작업 로그는 막히거나 없다(로그는 작업이 끝나야 받을 수 있다).
- 워크플로를 테스트하려면 작업 브랜치 push 트리거를 임시로 넣은 커밋을 push하고, 시작되면 곧바로 되돌린다(main에는 넣지 않는다). 사용자에게 Actions 탭의 Run workflow를 안내하는 방법도 있다.
- 사용자가 "병합까지 해 줘"라고 했으므로, PR을 만들면 병합하고 Pages 배포 성공과 라이브 `data/index.json`의 `latest`를 확인한다.
- 작업 브랜치가 병합된 뒤에는 `origin/main`에서 다시 시작한다(fast-forward).

## 커밋 전 점검
- `grep`으로 산출물·사이트·보고서에 키 값이 없는지(0건) 확인.
- 커밋에는 작은 산출물만(지수 시계열, 그림, 보고서, site/data). `data/`는 `.gitignore`.
- 커밋 메시지·주석·보고서는 한국어.
