#!/usr/bin/env bash
# 커밋된 판(git HEAD)의 web+api에, 지정한 작업 트리 파일만 덮어 운영에 배포한다.
# 같은 저장소를 여럿이 고치는 중에도 검증한 변경만 나가게 하려는 것.
#   사용: scripts/deploy_staged.sh api/app/core/db.py api/app/domain/ai/pipeline.py ...   (--prod 배포)
# 값은 Vercel 환경 변수에서 온다. 목 자료는 비운다(deploy_full.sh 와 같은 규칙).
# 올리기 전에 scripts/_deploy_guard.sh 가 확인한다: HEAD 가 origin/main(아니면 사람이 확인) · 커밋 표식(덮은 파일은 dalbitOverlay 로 남는다).
# 작업 트리는 일부러 더러워도 된다(HEAD + 지정 파일만 올라간다). 비밀 파일(.env*·*.env·*.pem·*.key·credentials*.json·*service-account*.json·id_rsa*·*.p12)은 덮을 수 없다. DEPLOY_DRY_RUN=1 이면 확인만.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/_deploy_guard.sh
for f in "$@"; do
  case "$(basename "$f")" in .env*|*.env|*.pem|*.key|credentials*.json|*service-account*.json|id_rsa*|*.p12) echo "배포 중단: 비밀 파일은 덮어 올릴 수 없다: $f" >&2; exit 2;; esac
done
deploy_guard staged "$@"
# 배포물을 모을 폴더: 매번 새로 만드는 0700 임시 폴더(고정 /tmp 경로는 같은 PC 의 다른 사용자가 미리 만들어 둘 수 있다). 끝나면 지운다
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/.vercel"
git archive HEAD web api | tar -x -C "$STAGE"
rm -r "$STAGE/api/tests" 2>/dev/null || true
for f in "$@"; do
  case "$f" in
    api/*|web/*) mkdir -p "$STAGE/$(dirname "$f")"; cp "$f" "$STAGE/$f"; echo "덮어씀: $f" ;;
    *) echo "api/ 또는 web/ 아래 파일만: $f" >&2; exit 2 ;;
  esac
done
printf '{"routes":[],"responses":[],"files":{}}' > "$STAGE/web/src/mocks/fixtures.json"
rm -f "$STAGE/web/public/mockServiceWorker.js"
cp vercel.json "$STAGE/vercel.json"
cp .vercel/project.json "$STAGE/.vercel/project.json"
cd "$STAGE"
vercel deploy --prod --yes "${DEPLOY_ARGS[@]}" 2>&1 | tail -15
