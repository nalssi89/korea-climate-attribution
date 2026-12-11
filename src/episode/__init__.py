"""사례 분석: 짧은 기간(수일~2주)의 위험기상·이상기후 사례를 고해상도 자료로 진단하고 기후인자와 잇는다.

    python -m src.episode --start 2026-11-26 --end 2026-12-10 --name 2026-12-rain

자료
- ERA5 0.25° 6시간 자료(Google ARCO-ERA5 원시 파일, 익명): 받을 수 있는 마지막 날까지
- ECMWF IFS 공개 자료 0시간 예보(분석장) 6시간 간격(Google 저장소 ecmwf-open-data, 익명): ERA5 뒤 기간
  ERA5와 겹치는 날로 두 자료를 교차 검증한다.
- KMA ASOS 일자료(전국 62개 지점, `KMA_API_KEY` 또는 `KMA_AUTHKEY`)
- 평년: 파이프라인이 만든 1.5° 일별 평년(1991~2020)과 WeatherBench2 일평균(가강수량, 500·700 hPa 기온)

영역은 동아시아·서태평양(10°S~60°N, 75~195°E), 0.5° 격자로 줄여 저장한다(원자료는 data/episode/, git 제외).
"""
from __future__ import annotations

import numpy as np

LAT = np.round(np.arange(60.0, -10.01, -0.5), 2)      # 북→남 (원자료 순서와 같게)
LON = np.round(np.arange(75.0, 195.01, 0.5), 2)
HOURS = (0, 6, 12, 18)

# 저장하는 변수: 이름 -> (단위, 설명)
VARS = {
    "msl": ("hPa", "해면기압"), "t2m": ("°C", "2 m 기온"), "tcwv": ("mm", "가강수량"),
    "ivt_u": ("kg/m/s", "수증기 수송(동서)"), "ivt_v": ("kg/m/s", "수증기 수송(남북)"),
    "cape": ("J/kg", "대류가용잠재에너지"), "frz": ("m", "0°C 고도"),
    "z500": ("m", "500 hPa 고도"), "t500": ("°C", "500 hPa 기온"), "t700": ("°C", "700 hPa 기온"),
    "t850": ("°C", "850 hPa 기온"), "u850": ("m/s", "850 hPa 동서풍"), "v850": ("m/s", "850 hPa 남북풍"),
    "q850": ("g/kg", "850 hPa 비습"), "u250": ("m/s", "250 hPa 동서풍"), "v250": ("m/s", "250 hPa 남북풍"),
    "w500": ("Pa/s", "500 hPa 연직속도"), "tp6": ("mm/6h", "6시간 강수량"), "sst": ("°C", "해수면온도"),
}
