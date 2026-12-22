# korea-climate-attribution

ERA5와 KMA 관측으로 최근 기간(반순·주·월·7일·30일) 북반구 전체의 기후인자를 찾고, 한반도를 포함한 동아시아 기온·강수 편차의 원인을 규명한다.
우랄블로킹, 성층권 돌연승온, 엔소의 영향을 중심으로 본다.

구현 계획은 [PLAN.md](PLAN.md)에 있다.

## 필요한 환경변수

| 이름 | 용도 |
|---|---|
| `CDSAPI_KEY` | Copernicus CDS / ECMWF ARCO 인증 |
| `KMA_API_KEY` | 기상청 API 허브 인증 |

키는 저장소에 넣지 않는다.

## 실행

```bash
pip install -r requirements.txt
python -m src.run                    # 받을 수 있는 가장 최근 날짜까지
python -m src.run --end 2026-11-18   # 끝 날짜 지정 (그날까지 30일을 분석)
python -m src.run --skip-fetch       # 받아 둔 자료로 계산과 보고서만 다시
```

`fetch → indices → diagnose → attribute → forcing → report → site` 순서로 돌고, 이미 받은 파일은 건너뛴다.
처음 실행하면 약 15 GB를 `data/`에 받는다.

| 단계 | 코드 | 산출물 |
|---|---|---|
| 1 자료 수집 | `src/fetch/` | `data/` (git 제외), `outputs/fetch_status.json`, `outputs/validation_overlap.csv` |
| 2 지수 계산 | `src/indices/` | `outputs/indices_daily.csv`, `outputs/events_*.csv`, `outputs/oni_monthly.csv` |
| 3 최근 한 달 진단 | `src/diagnose/` | `reports/figures/fig01~05`, `outputs/recent_summary.json` |
| 4 인자별 영향 | `src/attribute/` | `reports/figures/fig06~11`, `outputs/attribution.json` |
| 8 강제인자 | `src/forcing.py` | `outputs/forcing_*.csv/json`, `reports/figures/fig15~16` |
| 5 보고서 | `src/report/` | `reports/report_YYYY-MM-DD.html`, `reports/latest.html` |
| 기간 단위 | `src/periods.py`, `src/attribute/periods.py` | `outputs/periods_summary.json` (반순·주·월·최근 7일·30일) |
| SSW 사례 | `src/diagnose/ssw.py` | `outputs/ssw_case.json`, `reports/figures/fig12~13` |
| 6·7 사이트 | `src/export.py`, `src/asof.py`, `site/` | `site/data/`, 대시보드 `site/index.html`, 모식도 `site/schematic/` |

## 자료 경로

- 1979~2022: WeatherBench2 ERA5 일평균 (익명, 1.5°와 37층 512x256).
- 2023~최근: Google ARCO-ERA5 원시 netCDF (익명). 필요한 시각·위도 줄만 읽어 1.5°로 상자 평균한다.
- ECMWF ARCO(`CDSAPI_KEY`): 2026-11-26 실제 접속 확인. 기압면 저장소가 13층(50 hPa까지)이라 10·30 hPa가 없고
  끝 시각도 Google 원시 자료보다 이르다. 그래서 하루 파일 보충은 건너뛰고, 겹치는 날로 교차 검증만 한다.
- ERA5 뒤~어제: ECMWF IFS 공개 분석장(익명). 아래 "최신 날짜" 절.
- KMA ASOS(`KMA_API_KEY`, 없으면 `KMA_AUTHKEY`): 연 단위로 받아 ERA5 한반도 값과 비교한다. 사이트에는 전국 평균 편차만 싣는다.

## 최신 날짜: IFS로 채우고 ERA5로 바꾼다

ERA5는 5~6일 늦게 나온다. 그 뒤부터 어제(UTC)까지는 ECMWF IFS 현업 분석장(공개 자료, `gs://ecmwf-open-data`)으로
ERA5 일파일과 같은 모양의 하루 파일을 만들어 채운다(`src/fetch/ifs.py`).

- IFS 파일은 `data/ifs/`에 따로 두므로, ERA5가 나오면 병합할 때 저절로 ERA5를 쓴다. 어디까지 ERA5인지는 `data/merged/source.json`.
- 공개 자료에 없는 항목: 해수면온도·해빙은 마지막 ERA5 편차를 이어 쓰고, 30 hPa 극관 고도는 10·50 hPa 변화로 추정한다.
  2 m 기온·지표기온은 지역마다 한쪽으로 치우쳐(한반도 약 −0.6°C, 몽골 약 +0.9°C) 최근 10일의 격자별 평균 차를 뺀다.
  눈 깊이·토양수분은 지면 모형이 달라 마지막 ERA5 값에 IFS의 그 뒤 변화량을 더한다.
- 겹치는 최근 10일의 차이(IFS − ERA5)를 실행할 때마다 `outputs/validation_ifs.csv`와 대시보드 '방법과 한계'에 적는다.

## 기준일

대시보드와 모식도는 기준일을 고를 수 있다. 기준일 결과는 **그날까지의 자료만으로 다시 계산한 값**이다(그날 게시한 화면의 사본이 아니다).

```bash
python -m src.asof --from 2026-11-01   # 그날부터 빠진 기준일을 채운다
python -m src.asof                     # IFS로 만든 기준일 가운데 ERA5가 나온 것과 빠진 날만
```

| 파일 (`site/data/`) | 내용 |
|---|---|
| `index.json`, `trend.json` | 기준일 목록과 출처, 기준일에 따른 변화 |
| `asof/YYYY-MM-DD/` | 기준일마다 달라지는 것(진행 중인 기간, 최근 7일·30일, 지수, SSW, 강제인자) |
| `periods/` | 끝난 반순·주·월 (기준일과 무관해 한 벌) |
| `days/YYYYMMDD.json` | 모식도 하루치 장 (날짜마다 한 벌) |

## 매일 자동 갱신 (GitHub Actions)

`.github/workflows/daily-update.yml`이 매일 09:41(KST)에 돈다. 전날 18 UTC 분석과 6시간 예보가 00:30 UTC쯤 올라와야
어제 하루가 완성되기 때문이다. GitHub 예약 실행은 몇십 분에서 몇 시간 늦을 수 있다.

1. ERA5 완결일과 IFS로 채울 수 있는 마지막 날을 찾는다. 대시보드와 둘 다 같으면 바로 끝낸다.
2. `python -m src.daily`가 자료 수집·병합과 전체 분석을 다시 돌리고, 이제 ERA5가 나온 과거 기준일도 다시 계산해 '확정'으로 바꾼다.
3. 바뀐 `site/data/`를 main에 커밋하고 대시보드를 배포한다. `outputs/`(한 번에 약 11 MB)는 월요일이나 force 실행 때만 커밋한다.
   보고서 HTML과 그림은 실행마다 수 MB씩 저장소를 키우므로 자동 커밋에서 뺀다.

- 러너는 매번 새로 뜬다. WeatherBench2 과거 자료(약 19 GB)는 실행마다 다시 받는다.
  ARCO·IFS 일파일, 평년값, KMA, CDS 월평균처럼 바뀌지 않거나 날짜가 늘어나기만 하는 자료는 Actions 캐시로 이어받는다.
  첫 실행은 모든 자료를 받아야 해서 2~3시간, 그 뒤로는 30분~1시간 남짓 걸린다.
- 원자료는 러너의 큰 임시 디스크(`/mnt/kca-data`)에 둔다. 경로는 환경변수 `KCA_DATA_DIR`로 바꾼다.
- 키는 저장소 Settings → Secrets and variables → Actions에 `CDSAPI_KEY`, `KMA_AUTHKEY`로 넣는다.
  없으면 CDS 월평균 지면온도와 기상청 ASOS 갱신만 건너뛰고, 나머지는 익명 공개 자료로 돈다.
- 손으로 돌리기: Actions 탭 → "매일 자동 갱신" → Run workflow. 새 자료가 없어도 다시 계산하려면 force에 체크한다.

## 대시보드와 모식도

`python -m src.run --end YYYY-MM-DD` 마지막 단계가 `site/data/`를 갱신한다. 로컬에서 보려면

```bash
python -m http.server -d site 8000
```

`main`에 병합되면 GitHub Pages(https://nalssi89.github.io/korea-climate-attribution/)로 자동 배포된다.

## 사례 진단: 2026년 12월 초 겨울장마·우박

```bash
python -m src.episode --start 2026-12-01 --end 2026-12-10
```

ERA5(공개된 날까지)와 ECMWF IFS 공개 분석장(그 뒤), 기상청 ASOS 일자료로 6시간 장과 관측을 묶어 진단하고,
`site/case/`(대시보드)와 `site/case/3d/`(6시간 장으로 움직이는 3D 모식도)에 싣는다. 이미 받은 파일은 건너뛰며 `--skip-fetch`로 내려받기를 생략한다.

### 500 hPa 기압능 원인 진단 (11월 30일~12월 10일)

```bash
python -m src.episode.ridge --start 2026-11-30 --end 2026-12-10
```

사례 기간 한반도·일본 상층 기압능(30~45°N, 120~145°E 평균 Z500 편차)이 왜 생기고 머물렀는지 미리 정한 가설별로 수치화한다. 자료는 파이프라인의 ERA5 일별 1.5° 장(1979~)이다.
- 구조: 측고 분해(지상 고도 vs 1000~500 hPa 두께)와 공간 분해(북반구 평균 + 위도대 + 정체 파동 성분)
- 느린 배경: 장기 추세와 엘니뇨(11월 Niño3.4) 회귀 패턴 × 올해 값, 관측과의 공간상관
- 상류 파동열: 250 hPa Takaya-Nakamura 파동활동 플럭스, 5일 이동평균 250 hPa 남북풍의 시간-경도 단면, 과거 47년 겨울 지연 회귀(기압능 ← 0~12일 앞선 Z500)와 올해 앞선 장의 공간상관, 상류 전구 지수(6일 시차, 미리 고정)
- MJO 위상 합성, 국지 되먹임(850 hPa 온난 이류, 강수 잠열, 250 hPa 발산, 주변 해수면온도)
- 다중회귀: 대시보드와 같은 인자 + 상류 전구 지수, 올해를 뺀 같은 날짜 ±21일 10일 창으로 학습, 해 단위 교차검증
- 제트·성층권(`src/episode/upper.py`): 120~145°E 250 hPa 제트의 축(경도별 최대 풍속 위도)과 중심(30 m/s 넘는 바람의 풍속 가중 위도), 기압능 북쪽(45~55°N)·남쪽(25~35°N) 동서풍 편차와 해마다 기압능과의 상관. 자료에서 탐지한 SSW 기준 경과일, 극관 고도 시간-높이 단면, 과거 SSW 뒤 같은 경과일의 기압능 합성(부트스트랩, 아무 날 대비 p), 극소용돌이 세기와의 시차 상관, 기압능 상자 위 1000~10 hPa 고도·기온 편차
- 100일 시계열: 기압능·Niño3.4·필리핀해 기압·100 hPa 열속·10 hPa 동서풍·극관 고도·우랄·AO·NAO·스칸디나비아·동아시아 제트·한반도 기온·강수
- 산출물: `site/data/case/ridge.json`(사례 페이지 '500 hPa 기압능' 절), `outputs/case_2026-12_ridge.json`

### 지점 극값과 날씨 현상

```bash
python -c "from src.episode import fetch as F; F.kma_history(1973, 2025)"   # ASOS 11.15~12.31 과거 일자료(해마다 한 파일, 이어받기)
python -c "import datetime as d; from src.episode import fetch as F; F.kma_snow(d.date(2026,11,30), d.date(2026,12,10))"   # 적설 관측망 3시간
python -m src.episode.extremes --start 2026-11-30 --end 2026-12-10
```

기상청 API 허브는 동시 요청을 끊으므로 내려받기는 한 번에 하나씩 돌린다.
- 지점별 같은 날짜 창 순위(평균기온, 최고·최저기온의 최고, 강수량 합, 일강수 최대, 1시간 최다강수, 강수일, 강수 계속시간, 운량, 흐린 날, 일조). 30개 해 이상, 창 날짜 90% 이상 관측한 해만 비교
- 12월 극값 경신(1973년 이후 12월 지점 최댓값), 40개 해 이상 지점 묶음의 전국 평균 순위와 일별 흐름
- 강원 영동: ERA5 영동 앞바다 850 hPa 바람·기온, 0℃ 고도, 45°N−32°N 해면기압 차와 적설 관측망 최대 적설
- 산출물: `site/data/case/extremes.json`(사례 페이지 '지점별 극값' 절), `outputs/case_2026-12_extremes.json`

### 레이더 우박 띠 (제주, 12월 6일)

```bash
python -m src.episode.radar_hail
```
- 입력은 기상청 이중편파 레이더 우박 탐지 산출물 화면 갈무리입니다. `data/episode/radar/jeju_YYYYmmddHHMM.png`(KST, 10분 간격)로 두며, 저장소에는 넣지 않습니다.
- 화면의 관측 지점 13곳으로 람베르트 좌표에 맞추고(잔차 약 0.8 km), 지상우박·우박위험·우박가능 화소를 위경도와 면적으로 옮깁니다.
- 10분 화면 사이에 셀이 이동한 구간을 보간해 제주 육지 위 우박 띠의 면적을 구합니다. 보도 지점과의 거리, 분석장 바람과의 비교도 함께 냅니다.
- 띠 안 토지 구성은 ESA WorldCover 10 m(2021) N33E126 타일로 구합니다. 타일은 `data/episode/landcover/wc.tif`에 두며 익명으로 받을 수 있습니다. 면적은 국제 규격 축구장(105×68 m) 개수로도 환산합니다.
- 결과는 `outputs/case_2026-12_radar_hail.json`, `site/data/case/radar_hail.json`에 쓰이고, 사례 페이지 "우박 환경" 절에 지도로 나옵니다.
