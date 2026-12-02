# 2주차 협의 초안
현재 동작하는 API는 GET /api/health, GET /api/health/db다. 아래 주소와 형식은 연동을 위한 제안이다.

|동작|입력|처리 및 반환|
|---|---|---|
|POST /api/conversions|multipart 파일 file(PNG/JPG), width_mm, height_mm, thickness_mm(기본 3), keep_aspect_ratio, keyring_enabled|파일 해독과 치수 검증 → 윤곽·입체화 → 고유 경로에 STL 저장 → conversions 기록 → 201 및 id, filename, size_bytes, download_url, warnings 반환|
|GET /api/conversions/{id}/download|성공 기록 ID|해당 STL 첨부 다운로드. 기록 또는 파일이 없으면 404|

실패 예시: 빈 그림 422, 지원하지 않는 이미지 형식 415. 변환 실패 시 성공 기록을 만들지 않는다. DB 기록 실패 시 해당 요청에서 만든 파일을 정리한다. 파일 저장 경로는 서버가 결정한다.

합의할 항목: 파일 크기 상한, 비율 유지 시 기준 치수 및 다른 치수 계산 주체, 4mm 구멍 정의, 선폭 경고 기준, 파일 보관 기간. 출력물 높이와 정면에서 보이는 선폭은 별개다.
