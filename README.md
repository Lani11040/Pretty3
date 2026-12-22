# Pretty3
2D → 3D 프린터 변환 프로그램. 평면 그림을 굿즈용 STL로 변환하는 웹 프로젝트다. 로컬에서 그림 미리보기와 API를 통해 STL 변환·저장·다운로드를 시험할 수 있다. 최종 제출 예정일은 2027-02-20이다.

## 시작 (Windows PowerShell, 저장소 루트)
1. MySQL 8.4 Workbench에서 db/pretty3_schema.sql, db/pretty3_check.sql 순서로 실행한다. 기존 테이블에는 SHOW CREATE TABLE conversions로 구조를 대조한다. CREATE IF NOT EXISTS는 기존 테이블을 수정하지 않는다.
2. 아래 명령을 실행한다. DB에는 pretty3_dev에 접근 가능한 본인 로컬 계정을 쓴다. 비밀번호는 현재 PowerShell에서만 입력한다.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PRETTY3_DB_USER = Read-Host 'MySQL user'
$env:PRETTY3_DB_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'MySQL password' -AsSecureString)).Password
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```
3. http://127.0.0.1:8000/ 에서 PNG·JPG를 선택하거나 로고·손그림·키링 예제를 누른다. 가로와 두께를 정하고 **STL 만들기 → STL 다운로드**를 누른다. 비율 유지 시 세로는 원본 기준 예상값이며 결과에는 실제 윤곽 기준 치수가 표시된다. 파일을 더블클릭해 열면 API에 연결되지 않는다.
4. /api/health 는 서버, /api/health/db 는 테이블 접근을 점검한다. DB 기본값은 127.0.0.1:3306, pretty3_dev이며 PRETTY3_DB_HOST, PRETTY3_DB_PORT, PRETTY3_DB_NAME으로 변경할 수 있다.

[DB 설계서·ERD와 서버 구조도](docs/architecture.md) · [외부 서버 시험 배포](docs/deployment.md) · [기능설계도](docs/functional-design.md) · [API 명세](docs/api.md)

## 변환 API 실행
1. 로컬 MySQL 계정에 `pretty3_dev.conversions`의 SELECT와 INSERT 권한이 필요하다. 서버를 켜고 http://127.0.0.1:8000/api/health/db 에서 `{"status":"ok"}`를 확인한다.
2. http://127.0.0.1:8000/docs 에서 `POST /api/conversions` → **Try it out**을 누른다. 투명 배경의 로고 또는 밝은 바탕의 어두운 그림을 올리고 `width_mm`에 50을 입력한다. 비율 유지 시 `height_mm`의 **Send empty value**를 해제해 필드를 생략한다. 나머지는 기본값으로 **Execute**를 누른다.
3. 201 응답에 나온 `download_url` 앞에 `http://127.0.0.1:8000`을 붙여 연다. 결과 파일은 서버의 `outputs/`에 저장된다. 그림의 윤곽 비율이 5:4이면 적용 치수는 50×40×3mm다.
4. 성공한 변환마다 MySQL에 한 행이 생긴다. 결과를 다시 받아도 기록을 추가하지 않는다. 생성 후 168시간부터 다운로드를 차단하며 파일의 실제 삭제 시점은 미정이다. 현재 번호 기반 다운로드는 팀 로컬 테스트용이다.

```sql
SELECT id, original_filename, width_mm, height_mm, thickness_mm, output_size_bytes, created_at
FROM pretty3_dev.conversions ORDER BY id DESC LIMIT 5;
```

변환 로직의 회귀 테스트는 저장소 루트에서 `.\.venv\Scripts\python.exe -m unittest discover -s tests`로 실행한다.

## 팀 작업 위치
- frontend/ — 피그마 기반 그림 선택, 치수 설정, STL 변환 요청, 결과 표시와 다운로드.
- backend/main.py — 서버 진입점 및 DB 확인. backend/conversion/ — 윤곽선 추출·STL 생성 담당 위치.
- db/ — 현섭 담당 스키마와 되돌림 테스트. SQL은 공유하고 각자 로컬 DB에서 실행한다.
- docs/ — 화면 출처·기능 및 API 초안. CURSOR_PROMPT.md — Cursor에서 사용할 작업 지시문.

## 공동 작업
저장소를 clone한 뒤 최신 main에서 각자 브랜치를 만들고, 수정한 파일만 커밋하고, 자기 브랜치에 push한다. PR에서 실행 결과를 적고 다른 팀원 한 명이 확인한 뒤 병합한다. 깃허브 팀원 권한은 각자 브랜치에 push할 수 있는지 확인한다.

```sh
git switch main
git pull --ff-only
git switch -c feat/upload-screen
# 작업 후 변경 파일 확인
git status
git add frontend/index.html
git commit -m "feat: 그림 업로드 화면 수정"
git push -u origin feat/upload-screen
```
