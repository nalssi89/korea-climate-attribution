# 대시보드와 3D 모식도

## 구조
- `site/`가 GitHub Pages로 배포된다(main push 시 `pages.yml`). 자료는 `site/data/`(`src/export.py`가 만든다): 목록 `index.json`, 기준일별 `asof/날짜/`, 끝난 기간 `periods/`, 모식도 하루치 `days/날짜.json`. 매일 갱신해도 저장소가 크게 불지 않게 바뀌지 않는 것은 한 벌만 둔다.
- 주 대시보드 `site/index.html` + `assets/app.js, viz.js, forcing.js, style.css`. 기간 선택(최근 7·30일, 월·주·반순), 미완결 기간은 표시.
- 순환 모식도 `site/schematic/`, 사례 진단 `site/case/`(`case.js`), 사례 3D `site/case/3d/`(`diorama.js`, `mask.png`).
- 외부 스크립트는 고정 버전 CDN만(three.js r128). 원격 이미지·폰트에 기대지 않는다.

## 차트 요령
- 축 범위는 `Math.max`로 실제 최댓값까지 덮는다(분위수로 자르면 기록적인 값이 잘린다 — 실제로 일어난 실수).
- 수치 옆에 σ·순위·평년비를 같이 보여 준다. 출처·자료 끝 날짜·방법·한계를 페이지 하단에 둔다.
- 데스크톱과 모바일 둘 다 Playwright로 캡처해 콘솔 오류 0을 확인한다.

## three.js 디오라마 교훈 (r128)
- 실제 해안선: world-atlas 10m → 래스터 마스크 PNG(독도 등 작은 섬은 강제로 몇 px 키우고 '확대 표시' 명시).
- 지형·바다 텍스처는 541×361 정도면 충분. 바다 셰이더는 깊이 텍스처로 육지에서 `discard`.
- **z-fighting**: 상자 윗면과 바다면이 겹치면 해안에 커튼·얼룩이 생긴다 → 윗면 대신 옆면 4장을 따로 만들고, 해안 근처 해저를 부드럽게.
- 오버레이가 파도에 뚫리면 바다 위 오프셋을 키운다.
- 라벨은 `sizeAttenuation:false` 스프라이트로 화면 크기 고정(확대 시 거대해지는 문제 해결). 같은 H/L 라벨은 중복 제거.
- 지형 과장은 약하게. UI 패널 사이 가운데로 보이게 `camera.setViewOffset`.
- 모식값이 아니라 **자료 기반**일 때: 6시간 프레임(json)으로 기압·바람·IVT를 돌리고, 강조 사건(두 번째 강수 파동, 우박 지점)도 자료에서 고른다. 수치가 모식인지 자료인지 화면에 밝힌다.
- 검증: 스크립트 `node --check`, Playwright `--use-gl=swiftshader`로 단계별 스크린샷.
- Claude artifact로도 게시할 수 있다(`publish_files`, 다중 파일, `window.CASE_BASE="./"`). 같은 slug에 base_version으로 재게시.
- 겨울 ENSO 순환 모식도는 별도 스킬 `elnino-winter-3d`의 사양을 따른다.
