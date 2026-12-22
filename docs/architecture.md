# Pretty3 DB 설계서와 서버 구조도

2026-12-23 · [스키마](../db/pretty3_schema.sql) · [API 명세](api.md) · [배포 안내](deployment.md)

## 1. ERD

ERD는 데이터베이스에 어떤 항목을 저장하고 테이블끼리 어떻게 연결하는지 보여주는 그림이다.
현재는 변환 한 건당 `conversions`에 한 행을 넣는다. 회원, 원본 그림, 다운로드 이력 테이블은 없다. 외래 키도 없다.

```mermaid
erDiagram
    conversions {
        BIGINT id PK "unsigned, auto increment"
        VARCHAR original_filename "255"
        DECIMAL width_mm "9,3"
        DECIMAL height_mm "9,3"
        DECIMAL thickness_mm "9,3"
        BOOLEAN keep_aspect_ratio "default 1"
        BOOLEAN keyring_enabled "default 0"
        VARCHAR output_path UK "512"
        BIGINT output_size_bytes "unsigned"
        TIMESTAMP created_at "current timestamp"
    }
```

### 데이터 사전

MySQL 8.4 · `pretty3_dev.conversions` · InnoDB · utf8mb4. 모든 열은 필수다. PK는 행을 식별하는 기본 키, UK는 중복을 막는 고유 키다.

| 열 | 의미와 제약 | 5:4 로고 예시 |
|---|---|---|
| id | DB가 자동으로 부여하는 양의 번호 | 42 |
| original_filename | 업로드한 파일의 이름만 저장. 빈 이름 금지 | logo.png |
| width_mm | 여백을 뺀 그림의 가로, 양수 | 50.000 |
| height_mm | 비율 유지 시 실제 윤곽으로 계산한 세로, 해제 시 사용자가 입력한 세로. 양수 | 40.000 |
| thickness_mm | 압출 두께, 양수, 기본 3 mm | 3.000 |
| keep_aspect_ratio | 비율 유지 여부, 기본 1 | 1 |
| keyring_enabled | 관통 구멍 여부, 기본 0 | 0 |
| output_path | 서버에서 생성한 결과 상대 경로. 비어 있거나 중복될 수 없음 | outputs/tmpabc123.stl |
| output_size_bytes | 저장된 파일의 실제 바이트 수, 양수 | 76284 |
| created_at | INSERT 시 DB가 기록하는 시각. 다운로드해도 갱신하지 않음 | 생성 시각 |

원본 이미지는 변환 후 영구 보관하지 않는다. STL 본문은 파일로 저장한다. 화면용 파일명 `pretty3-42.stl`과 다운로드 주소는 요청 시 번호로 만든다.
앱 계정은 SELECT와 INSERT만 필요하다. 기본 키 조회로 만료 여부를 검사하므로 별도 만료 인덱스가 필요하지 않다.

## 2. 서버 구조도

```mermaid
flowchart TD
    A["브라우저"] -->|"GET /"| B["FastAPI · backend/main.py"]
    B -->|"정적 파일"| C["frontend · HTML, CSS, JS"]
    C -->|"그림 선택과 치수 미리보기"| A
    A -->|"변환 POST · 다운로드 GET"| D["FastAPI · backend/conversions.py"]
    D -->|"파일과 옵션"| E["윤곽 추출과 압출 · outline.py"]
    E -->|"STL과 적용 치수"| D
    D -->|"저장 또는 조회"| F["backend/storage.py"]
    F -->|"INSERT · SELECT"| G[("MySQL · conversions")]
    F -->|"쓰기 · 읽기"| H["outputs · STL 파일"]
    D -->|"201 JSON · 200 STL · 오류 안내"| A
```

브라우저는 같은 FastAPI 서버에서 화면과 API를 받는다. DB 비밀번호와 실제 파일 경로는 브라우저에 전달하지 않는다.
`GET /api/health`는 서버 응답, `GET /api/health/db`는 DB 연결과 테이블 읽기 권한을 점검한다. 실제 쓰기는 변환으로 확인한다.

## 3. 성공과 실패의 경계

1. 그림을 고르면 브라우저에서 미리 본다. 비율 유지를 켜면 세로 입력은 전송하지 않는다. 서버는 바깥 여백을 뺀 실제 윤곽으로 세로를 구한다.
2. 서버가 파일과 옵션을 검증한 뒤 내부 구멍을 살려 입체로 만든다. 공간이 부족한 키링은 422로 안내한다.
3. 서버는 고유한 STL 파일을 쓴 뒤 DB에 한 행을 저장하고 커밋한다. 성공 응답은 201이다. INSERT가 실패하면 이번 파일을 정리한다. 커밋 응답이 끊기면 새 연결로 저장 여부를 대조한다. 확인할 수 없는 파일은 보존하고 운영자가 점검한다.
4. 다운로드는 DB에서 번호와 생성 시각을 확인한다. 604,800초가 되기 전만 허용한다. 경로와 바이트 수도 확인한다. 만료·누락은 404, DB 장애·파일 크기 불일치는 503으로 처리한다. 재다운로드는 새 행을 만들지 않는다.
5. 만료된 파일을 자동 삭제하는 작업은 없다. 공개 전에 접근 제어와 물리 삭제 정책을 정해야 한다.

## 4. Workbench 검수

브라우저에서 변환한 파일명이 `pretty3-42.stl`이라면 아래 42를 그 번호로 맞춘다. 같은 파일을 두 번 받은 뒤에도 행과 생성 시각이 그대로인지 본다.

```sql
SELECT id, original_filename, width_mm, height_mm, thickness_mm,
       keep_aspect_ratio, keyring_enabled, output_size_bytes, created_at,
       UNIX_TIMESTAMP(created_at) + 604800 > UNIX_TIMESTAMP() AS within_window
FROM pretty3_dev.conversions
WHERE id = 42;
```

`within_window`가 1이면 시간 조건을 만족한다. 실제 파일이 없거나 손상된 경우는 다운로드로 따로 확인한다.
