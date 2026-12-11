# 자료: ERA5 · ASOS · 보조 자료

## 경로 선택 (빠른 것부터)
| 기간 | 자료 | 접근 | 비고 |
|---|---|---|---|
| 1979~2022 | WeatherBench2 ERA5 일평균 1.5°(13층), 512x256(37층, 성층권) | `gs://weatherbench2/...` 익명 | 약 19 GB, 15~20분 |
| 2023~최근 | Google ARCO-ERA5 **원시** 파일(날짜·변수별 netCDF) | `gcp-public-data-arco-era5/raw/...` 익명 | 일 파일로 줄여 저장, 1년 약 8분(6프로세스) |
| 최근 며칠 | ECMWF ARCO(ERA5T) → 그래도 없으면 CDS API | `CDSAPI_KEY` | CDS는 대기열이 길다. 한 번에 1건만 |
| ERA5 이후 | ECMWF IFS 공개 자료 0시간 예보(분석장) | `gs://ecmwf-open-data` 익명 | 색인(.index)으로 필요한 GRIB 메시지만 바이트 범위로 |
| 관측 | 기상청 API 허브 ASOS 일자료 `kma_sfcdd3.php` | `KMA_API_KEY`/`KMA_AUTHKEY` | 연 단위 요청이 월 단위보다 훨씬 빠르다 |
| MJO | NOAA PSL ROMI 실시간 지수 | 익명 | `romi.cpcolr.1x.txt` |
| ENSO | NOAA ONI | 익명 | |

- ARCO Zarr는 반드시 `chunks=None`으로 연다(그렇지 않으면 dask 그래프가 터진다).
- 대기열이 없는 경로(ARCO, WB2)를 먼저 쓴다. CDS는 꼭 필요한 것만, 한 건씩, 끝난 뒤 다음.
- 내려받기는 이미 있는 파일을 건너뛰게 만들어 다시 실행하면 이어받는다. `.part`로 쓰고 끝나면 이름을 바꾼다(`atomic_to_netcdf`).

## ERA5 공개 시각 (실측, 2026-12)
- 날짜 D의 Google ARCO 원시 파일은 **D+6일 00~03 UTC(09~12 KST)에 올라오기 시작**하고, 대개 02~04 UTC에 다 올라온다. 늦으면 08 UTC(17 KST).
- 완결일은 `arco_raw.latest_complete_date()`가 모든 항목 파일의 앞 8바이트를 읽어 확인한다.
- `--end`를 완결일 이하로 주면 CDS 하루 단위 보충(느림)을 타지 않는다.

## 병합과 격자
- 모든 장을 1.5°(경도 0~358.5, 북반구 0~90N; SST는 30S부터; 강수 `tp`는 동아시아만, `tp_nh`는 북반구) 일별로 맞춰 `data/merged/{name}.nc`로 이어 붙인다(변수당 약 1 GB, 합계 22 GB).
- 0.25° → 1.5°는 cos 위도 가중 상자 평균(`box_regrid`). 강수는 일 누적(00~23 UTC 시각값 합), m → mm/일.
- WB2와 ARCO 겹침 구간(2023-01-01~09)으로 편향·RMSE·상관과 강수 날짜 기준(±1일 시차 상관)을 검증한다(`outputs/validation_overlap.csv`).
- 512x256 격자는 극점이 없어 90N을 88.5N 동서평균으로 채운다.
- 평년 1991~2020, 일별 평년은 `data/clim/`(필요하면 `field_clim`이 만든다).

## 메모리·디스크 함정
- 병합은 1979년부터의 장을 메모리에 올린다. 같은 프로세스에서 지수 계산까지 하면 15 GB 컨테이너에서 OOM이 났다 → 수집·병합은 **별도 프로세스**로.
- `df`의 Avail 0은 세션 디스크 한도 소진일 수 있다. 큰 중간 파일(WB2 원본 등)을 병합 뒤 지운다.
- 원자료는 `data/`(또는 `KCA_DATA_DIR`)에 두고 커밋하지 않는다.

## ASOS(기상청) 요령
- 응답 열 위치는 `help=1` 응답의 `# N. FIELD :` 줄에서 찾는다(TM, STN, TA_AVG, RN_DAY).
- 서버가 연결을 자주 끊는다: 요청마다 재시도, 연도별 파일을 ThreadPool(6)로 병렬 수집하면 훨씬 빠르다. 중단되면 빠진 해만 다시.
- 전국 평균은 62개 지점 중 56개 이상 관측이 있는 날만(`MIN_STATIONS`). 평년비·순위는 1979년 이후 같은 기간과 비교.
- 요청 주소에 키가 들어가므로 예외 문자열을 그대로 로그에 남기지 않는다(종류만).

## 확인 명령
```bash
python -c "from src.fetch import arco_raw; print(arco_raw.latest_complete_date())"
python -m src.run --end YYYY-MM-DD            # 완결일까지 전체
python -m src.run --skip-fetch --steps forcing,report,site
```
