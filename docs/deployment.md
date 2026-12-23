# 외부 서버 시험 배포

목표는 팀 전용 Linux 서버 한 대에서 화면, FastAPI, MySQL 8.4와 STL 보관을 함께 시험하는 것이다. 클라우드 업체와 지역은 미정이다. 현재 구성은 외부에 공개하지 않는다.

## 1. 서버 준비

- 같은 커밋의 저장소 전체와 Docker Engine 28 이상, Compose v2 이상을 준비한다. 서버의 8000 포트는 비워 둔다. 개인 PC의 MySQL과 STL은 자동으로 이전되지 않는다.
- 서버 방화벽과 클라우드 네트워크에서는 관리자가 사용하는 IP의 SSH만 허용한다. 3306과 8000은 공개하지 않는다.
- 저장소 루트에서 아래 명령으로 새 비밀번호 두 개를 서버에만 생성한다. 기존 `.env`가 있으면 덮어쓰지 않는다. 서버 셸에 동일 이름의 환경변수가 있으면 그 값이 우선하므로 새 세션에서 진행한다.

```sh
docker version
docker compose version
git rev-parse HEAD
umask 077
if [ ! -e .env ]; then
  python3 - <<'PY'
import secrets
with open(".env", "x", encoding="utf-8") as f:
    for key in ("PRETTY3_MYSQL_ROOT_PASSWORD", "PRETTY3_DB_PASSWORD"):
        print(key, secrets.token_hex(32), sep="=", file=f)
PY
fi
git check-ignore .env
docker compose config -q
```

마지막 두 명령에서 각각 `.env` 출력과 설정 검사 성공을 확인한다. 비밀번호, 전체 설정 출력, DB 백업, STL은 Git이나 채팅에 공유하지 않는다.

## 2. 첫 기동과 확인

```sh
docker compose up -d --build --wait
docker compose ps
curl -fsS http://127.0.0.1:8000/api/health
curl -fsS http://127.0.0.1:8000/api/health/db
```

두 서비스가 healthy이고 두 응답이 모두 `{"status":"ok"}`여야 한다. 실패하면 `docker compose logs --tail=60 web db`를 서버 안에서 확인한다. Python 3.14용 배포 패키지가 없는 CPU에서는 빌드가 실패할 수 있다. 사용할 서버의 CPU에서 빌드하고 한 번 변환해 본 뒤 용량을 정한다. 손그림 자동 보정 변환 한 건은 작업 한도 안에서 메모리를 최대 약 0.5GB 쓸 수 있다([5주차 보고서 6-1장](week5-test-report.md)).

- 새 MySQL 데이터 볼륨에서만 최초 초기화가 실행된다. 컨테이너가 `pretty3_app`을 만든 뒤 `db/pretty3_schema.sql`과 `db/compose_grants.sql`을 순서대로 읽는다. 앱에는 변환 테이블 SELECT·INSERT만 준다. 기존 데이터 볼륨에서 비밀번호 변경이나 스키마 수정은 별도로 처리한다.
- 로컬 Workbench에서 `compose_grants.sql`을 실행할 필요가 없다.
- 웹은 DB 조회가 통과한 뒤 시작한다. DB는 내부 네트워크만 사용하고 웹은 서버의 127.0.0.1에만 연결한다.

## 3. 내 PC에서 시험

Windows PowerShell에서 아래 주소를 실제 SSH 계정과 서버 주소로 바꾼다. SSH 터널은 내 PC 포트와 서버 내부 포트를 암호화된 연결로 이어 준다.

```powershell
ssh -N -L 127.0.0.1:18000:127.0.0.1:8000 USER@SERVER
```

1. 창을 열어 놓고 PC에서 http://127.0.0.1:18000/ 을 연다. 로컬 개발 서버 8000과 구분한다.
2. 예제 하나를 변환해 파일을 두 번 받는다. 결과 번호와 실제 파일 크기를 기록한다. 바깥 여백이 있는 5:4 그림은 가로 50, 두께 3으로 50×40×3 mm가 나와야 한다.
3. 서버에서 `docker compose restart` 후 상태가 회복되면 브라우저에서 `http://127.0.0.1:18000/api/conversions/42/download`의 42를 방금 나온 번호로 바꿔 다시 받는다. 같은 파일 크기를 확인한다. 168시간 후에는 404가 정상이다.

## 4. 백업, 업데이트, 되돌리기

- `mysql_data`는 DB, `stl_files`는 결과 파일이다. 한쪽만 복원하면 다운로드가 깨질 수 있다. 점검 시간에 웹을 중지하고 DB 덤프와 STL 볼륨 복사본을 같은 시점으로 보관한다. 저장소 바깥의 권한을 제한한 경로를 사용한다.
- 업데이트 전에 현재 커밋과 이미지 버전을 기록한다. 새 버전을 올린 뒤 위 두 상태 검사와 실제 변환을 반복한다. 장애 시 이전 커밋의 앱 이미지를 같은 Compose 프로젝트와 볼륨에 연결한다. DB 변경이 있었다면 복제한 백업에서 복원 시험을 먼저 한다.
- 일시 중지에는 `docker compose stop`, 재시작에는 `docker compose start`를 사용한다. `down -v`는 저장된 DB와 STL 볼륨까지 지우므로 사용하지 않는다.

## 5. 공개 전 남은 일

현재 다운로드 주소에는 순차 번호가 들어가고 소유자 검사가 없다. 서버에 접근할 수 있는 사람이 다른 사람의 결과를 받을 수 있다. 팀 시험에는 민감하지 않은 그림만 사용한다.

- 로그인과 소유자 확인 또는 충분히 긴 임의의 다운로드 토큰을 도입하고 다른 사람의 결과에 접근할 수 없는지 시험한다.
- HTTPS, 업로드 본문과 요청 횟수 제한, 동시 변환 수 제한, 관리용 문서와 상태 경로의 접근 범위를 정한다.
- 서버 디스크 사용량을 감시한다. 168시간 후 다운로드 차단과 실제 파일 삭제는 별개다. 삭제 시점, 백업 보존 기간, 장애 시 복원 절차를 합의하고 시험한다.

참고 자료는 [Compose 시작 순서](https://docs.docker.com/compose/how-tos/startup-order/), [포트 공개 범위](https://docs.docker.com/engine/network/port-publishing/), [MySQL 공식 이미지 초기화](https://github.com/docker-library/mysql/blob/master/8.4/docker-entrypoint.sh)다.
