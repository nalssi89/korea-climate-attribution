# 사례 분석 (수일~2주: 폭우·우박·겨울장마 등)

```bash
python -m src.episode --start 2026-12-01 --end 2026-12-10 [--skip-fetch]
```
- 자료: ERA5 0.25° 6시간(Google ARCO 원시) → 0.5°로 줄여 `data/episode/`; ERA5 이후는 IFS 분석장; ASOS 일자료; 평년은 파이프라인 1.5° 평년 + WB2.
- 변수: 해면기압, 2 m·850·700·500 hPa 기온, 가강수량, IVT(1000–300 hPa 적분), CAPE, 0°C 고도, 500 hPa 고도·연직속도, 바람, 6시간 강수, SST.
- **교차 검증**: ERA5와 IFS가 겹치는 날의 공간 상관(실례: msl 0.998, tcwv 0.997, z500 1.000, CAPE 0.767 — CAPE는 정의 차이)을 보고서에 싣는다.
- 평년 함수가 (doy, lon, lat) 순서로 돌려주면 브로드캐스트 오류 → `transpose("time","lat","lon")`.
- 산출물: `site/data/case/{case,maps,frames}.json`, `outputs/case_YYYY-MM.json`, `reports/case_*.html`, 그림 fig17~19.
- 우박 진단: MUCAPE, 500 hPa 한기(또는 상대적 기온), 0°C 고도, 연직 시어. 보고 지점은 자료(관측·보도 목록)에서 만든다.
- 사례 페이지는 그 사례를 위한 고정 분석이라 주기 갱신 대상이 아니다. ERA5가 새로 나오면 IFS 구간을 ERA5로 바꿔 다시 돌릴지 사용자에게 묻는다.
