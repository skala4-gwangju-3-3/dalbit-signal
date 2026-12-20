#!/usr/bin/env bash
# 배포 스크립트(deploy_full·deploy_backend·deploy_staged)가 source 해서 쓰는 배포 전 확인. 직접 실행하지 않는다.
#   deploy_guard <full|backend|staged> [덮을 파일...]
# 확인(하나라도 어기면 명확한 메시지와 함께 비-0 으로 끝난다. 아무것도 올리기 전에):
#   1) 깨끗한 트리: 올라가는 범위에 커밋 안 된 변경·새 파일이 없다
#        Vercel 이 실제로 받는 범위만 본다(배포물 = web·api·vercel.json·.vercel/project.json. 루트의 .omc/ 같은 로컬 도구 폴더는 올라가지 않으므로 막지 않는다).
#        full    = web/ api/ vercel.json (작업 트리째 올린다)   backend = api/ 와 vercel.json (web 은 git HEAD)   staged = 확인 안 함(HEAD + 지정 파일만)
#        git status 설정(status.showUntrackedFiles)과 상관없이 새 파일을 모두 본다
#   1b) 키·비밀 파일: web·api 아래에 추적 중인 .env*(.env.example 제외)·*.env·*.pem·*.key·credentials*.json·*service-account*.json·id_rsa*·*.p12 가 있으면 중단한다.
#        node_modules·.venv 등 의존성·rsync 제외 폴더는 훑지 않는다. 배포 스크립트는 rsync 뒤에 deploy_report_ignored 로 '무시됐지만 올라가는 파일'을 요약한다(이름 규칙 밖의 *.log 같은 것)
#        .gitignore 로 무시된 같은 이름의 파일은 git status 에 안 보이지만 작업 트리째 올리는 rsync 에 실릴 수 있어서, 스크립트가 rsync 에서 빼고 여기서 알려 준다
#   1c) .vercel/project.json(체크아웃 폴더마다 따로 있다)과 vercel 명령이 있다. DRY_RUN 도 확인한다
#   2) HEAD 가 origin/main 과 같다. 다르면 사람이 확인한다: 터미널이면 y 를 묻고, 터미널이 아니면 중단한다(로컬 ref 기준이라 먼저 git fetch 해 둔다)
#   3) 커밋 표식: vercel deploy 의 메타(-m dalbitCommit·dalbitDirty·dalbitOnMain·dalbitOverlay)와 실행 환경 변수 DALBIT_COMMIT_SHA 로 남긴다 → DEPLOY_ARGS
#        변경이 섞인 배포(DEPLOY_ALLOW_DIRTY=1·deploy_staged 의 덮은 파일)는 DALBIT_COMMIT_SHA 끝에 -dirty 를 붙여 헬스 version(앞 12자리-dirty)에서 구분된다
#   4) DEPLOY_RUN_CI=1 이면 scripts/ci_local.sh(기본 단계)를 먼저 돌려 통과해야 한다
# 우회·옵션(환경 변수):
#   DEPLOY_ALLOW_DIRTY=1     커밋 안 된 변경이 있어도 올린다(표식에 dalbitDirty=1)
#   DEPLOY_ALLOW_NON_MAIN=1  HEAD 가 origin/main 이 아니어도 묻지 않고 올린다(표식에 dalbitOnMain=0)
#   DEPLOY_RUN_CI=1          배포 전에 ci_local.sh 를 돌린다
#   DEPLOY_DRY_RUN=1         위 확인만 하고 올리지 않는다(종료 코드 0 이면 확인 통과)
#   DEPLOY_MAIN_REF          기준 ref(기본 origin/main)
deploy_guard() {
  local mode="$1"; shift
  local root; root="$(git rev-parse --show-toplevel 2>/dev/null)" || { echo "배포 중단: git 저장소가 아니다" >&2; exit 1; }
  local head dirty=0 on_main=1 changes="" ref="${DEPLOY_MAIN_REF:-origin/main}" overlay=""
  head="$(git rev-parse HEAD)"

  case "$mode" in
    full)    changes="$(git -C "$root" status --porcelain --untracked-files=all -- web api vercel.json)";;
    backend) changes="$(git -C "$root" status --porcelain --untracked-files=all -- api vercel.json)";;
    staged)  overlay="$*"; [ -n "$overlay" ] && dirty=1;;
    *) echo "deploy_guard: 알 수 없는 모드 $mode" >&2; exit 2;;
  esac
  if [ -n "$changes" ]; then
    if [ "${DEPLOY_ALLOW_DIRTY:-}" = 1 ]; then
      dirty=1; echo "경고: 커밋 안 된 변경이 있지만 DEPLOY_ALLOW_DIRTY=1 이라 올린다(표식 dalbitDirty=1)" >&2
    else
      echo "배포 중단: 커밋 안 된 변경·새 파일이 있다. 운영에 올라가는 코드가 어느 커밋인지 보장할 수 없다." >&2
      echo "$changes" | head -20 >&2
      echo "→ 커밋하거나 되돌린 뒤 다시 실행한다. 그래도 올리려면 DEPLOY_ALLOW_DIRTY=1 (표식에 dirty 로 남는다)." >&2
      exit 1
    fi
  fi

  # 키·비밀 파일: 추적 중이면 중단, 무시돼 있으면(올라갈 뻔한 것) 알린다. 기본 이름 판정은 파일 이름만 본다
  local secretish='(^|/)(\.env[^/]*|[^/]*\.env|[^/]*\.pem|[^/]*\.key|credentials[^/]*\.json|[^/]*service-account[^/]*\.json|id_rsa[^/]*|[^/]*\.p12)$' tracked_secret="" ignored_secret=""
  tracked_secret="$(git -C "$root" ls-files -- web api | grep -E "$secretish" | grep -vE '(^|/)\.env\.example$' || true)"
  if [ -n "$tracked_secret" ]; then
    echo "배포 중단: 키·비밀 파일이 git 에 추적돼 있다(올라갈 수 있다):" >&2
    echo "$tracked_secret" | head -20 >&2
    echo "→ git rm --cached 로 빼고 .gitignore 에 넣은 뒤 다시 실행한다. 이미 커밋된 값은 회전한다." >&2
    exit 1
  fi
  if [ "$mode" != staged ]; then
    local scope="web api"; [ "$mode" = backend ] && scope="api"
    # 의존성 폴더(node_modules·.venv)와 rsync 가 어차피 빼는 폴더는 알림에서 뺀다(certifi 의 cacert.pem 같은 파일이 20줄을 채워 진짜 키 파일이 묻힌다)
    local skipdirs='(^|/)(node_modules|\.venv|\.next|test-results|playwright-report|__pycache__|\.pytest_cache|\.ruff_cache|\.mypy_cache|\.schemathesis|tests)/'
    ignored_secret="$(git -C "$root" ls-files -o -i --exclude-standard -- $scope | grep -vE "$skipdirs" | grep -E "$secretish" || true)"
    [ -n "$ignored_secret" ] && { echo "알림: 무시된 키·비밀 파일이 있다. 배포물에서 뺀다(rsync 제외):" >&2; echo "$ignored_secret" | head -20 >&2; }
  fi

  if [ ! -f "$root/.vercel/project.json" ]; then
    echo "배포 중단: $root/.vercel/project.json 이 없다. 이 체크아웃은 Vercel 프로젝트에 연결돼 있지 않다(연결 파일은 체크아웃 폴더마다 따로다)." >&2
    echo "→ 연결된 체크아웃에서 .vercel/project.json 을 복사하거나 vercel link 를 한다." >&2
    exit 1
  fi
  command -v vercel >/dev/null 2>&1 || { echo "배포 중단: vercel 명령이 없다(PATH 확인)." >&2; exit 1; }

  local main_sha=""; main_sha="$(git rev-parse --verify -q "$ref" 2>/dev/null || true)"
  if [ "$main_sha" != "$head" ]; then
    on_main=0
    if [ "${DEPLOY_ALLOW_NON_MAIN:-}" = 1 ]; then
      echo "경고: HEAD(${head:0:12}) 가 $ref(${main_sha:0:12}) 와 다르지만 DEPLOY_ALLOW_NON_MAIN=1 이라 올린다" >&2
    elif [ -t 0 ]; then
      printf 'HEAD(%s) 가 %s(%s) 와 다르다. 그래도 운영에 올릴까? [y/N] ' "${head:0:12}" "$ref" "${main_sha:0:12}" >&2
      local ans=""; read -r ans || true
      [ "$ans" = y ] || [ "$ans" = Y ] || { echo "배포 중단: 사용자가 취소했다" >&2; exit 1; }
    else
      echo "배포 중단: HEAD(${head:0:12}) 가 $ref(${main_sha:-없음}) 와 같은 커밋이 아니다." >&2
      echo "→ main 에 합친 뒤 실행하거나(먼저 git fetch), 확인하고 올리려면 DEPLOY_ALLOW_NON_MAIN=1." >&2
      exit 1
    fi
  fi

  if [ "${DEPLOY_RUN_CI:-}" = 1 ]; then
    echo "== 배포 전 게이트(scripts/ci_local.sh)" >&2
    bash "$root/scripts/ci_local.sh" || { echo "배포 중단: 게이트 실패" >&2; exit 1; }
  fi

  DEPLOY_SHA="$head"
  # 헬스 version 에서도 변경이 섞인 배포를 알아보게 한다: 변경이 섞였으면 끝에 -dirty(깨끗하면 그대로. api 가 앞 12자리 + -dirty 로 보인다)
  local mark="$head"; [ "$dirty" = 1 ] && mark="$head-dirty"
  DEPLOY_ARGS=(-m "dalbitCommit=$head" -m "dalbitDirty=$dirty" -m "dalbitOnMain=$on_main" -e "DALBIT_COMMIT_SHA=$mark")
  [ -n "$overlay" ] && DEPLOY_ARGS+=(-m "dalbitOverlay=${overlay// /,}")
  if [ "${DEPLOY_DRY_RUN:-}" = 1 ]; then
    echo "DRY-RUN: 확인 통과(${mode}, 커밋 ${head:0:12}, dirty=$dirty, on_main=$on_main). 올리지 않는다."
    exit 0
  fi
  echo "배포 확인 통과: 커밋 ${head:0:12} (dirty=$dirty, on_main=$on_main)"
}

# rsync 가 모은 배포물($1)에 들어간 '무시된(.gitignore) 파일'을 요약한다(배포가 직접 만드는 web/src/mocks/fixtures.json·postinstall 이 만드는 web/public/fonts/ 는 뺀다). 이름 규칙(secretish)으로 걸러지지 않은 것(*.log 등)도 여기서 보인다. 알림일 뿐 종료 코드는 0
deploy_report_ignored() {
  local stage="$1" root list n
  root="$(git rev-parse --show-toplevel)"
  list="$(cd "$stage" && find web api -type f 2>/dev/null | sort | git -C "$root" check-ignore --stdin 2>/dev/null \
    | awk '$0 != "web/src/mocks/fixtures.json" && index($0, "web/public/fonts/") != 1' || true)"
  [ -n "$list" ] || return 0
  n="$(printf '%s\n' "$list" | wc -l | tr -d ' ')"
  echo "알림: .gitignore 로 무시된 파일 ${n}개가 배포물에 들어간다(rsync). 필요 없으면 지우고 다시 배포한다:" >&2
  printf '%s\n' "$list" | awk 'NR <= 20' >&2  # head -20 은 목록이 파이프 버퍼보다 크면 pipefail 로 배포를 멈춘다
  [ "$n" -gt 20 ] && echo "  … 외 $((n - 20))개" >&2
  return 0
}
