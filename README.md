# Pretty3
2D → 3D 프린터 변환 프로그램. 평면 그림을 굿즈용 STL로 변환하는 웹 프로젝트다. 이번 시작본은 화면 입력과 DB 연결을 각각 점검하는 용도이며, 최종 제출 예정일은 2027-02-20이다.

## 시작 (Windows PowerShell, 저장소 루트)
1. MySQL 8.4 Workbench에서 db/pretty3_schema.sql, db/pretty3_check.sql 순서로 실행한다. 기존 테이블에는 SHOW CREATE TABLE conversions로 구조를 대조한다. CREATE IF NOT EXISTS는 기존 테이블을 수정하지 않는다.
2. 아래 명령을 실행한다. DB에는 pretty3_dev에 접근 가능한 본인 로컬 계정을 쓴다. 비밀번호는 현재 PowerShell에서만 입력한다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:PRETTY3_DB_USER = Read-Host 'MySQL user'
$env:PRETTY3_DB_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'MySQL password' -AsSecureString)).Password
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload
```
3. http://127.0.0.1:8000/ 에서 PNG·JPG를 골라 원본 미리보기를 확인한다. /api/health 는 서버, /api/health/db 는 테이블 접근을 점검한다. DB 기본값은 127.0.0.1:3306, pretty3_dev이며 PRETTY3_DB_HOST, PRETTY3_DB_PORT, PRETTY3_DB_NAME으로 변경할 수 있다.

## 팀 작업 위치
- frontend/ — 피그마 기반 화면. 현재는 파일 선택과 원본 미리보기만 구현.
- backend/main.py — 서버 진입점 및 DB 확인. backend/conversion/ — 윤곽선 추출·STL 생성 담당 위치.
- db/ — 현섭 담당 스키마와 되돌림 테스트. SQL은 공유하고 각자 로컬 DB에서 실행한다.
- docs/ — 화면 출처·기능 및 API 초안. CURSOR_PROMPT.md — Cursor에서 사용할 작업 지시문.

## 공동 작업
첫 등록은 기존 저장소를 clone한 뒤 이 압축의 내용만 복사한다. 기존 README나 설정과 겹치면 필요한 부분을 병합한다. 이후 최신 main에서 각자 브랜치를 만들고, 수정한 파일만 커밋하고, 자기 브랜치에 push한다. PR에서 실행 결과를 적고 다른 팀원 한 명이 확인한 뒤 병합한다. 깃허브 팀원 권한은 각자 브랜치에 push할 수 있는지 확인한다.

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
