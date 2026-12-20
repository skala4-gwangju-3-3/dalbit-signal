#!/usr/bin/env bash
# 시험 결과 폴더에 세션 쿠키(dalbit_session=…, Fernet 토큰 gAAAA…)가 남았는지 본다. 값은 찍지 않고 파일 이름과 줄 수만 낸다.
#   사용: scripts/scan_secrets_in_results.sh [폴더=loadtest/results]     종료 코드: 0 깨끗함, 1 발견, 2 폴더 없음
set -uo pipefail
DIR="${1:-$(cd "$(dirname "$0")/.." && pwd)/loadtest/results}"
[ -d "$DIR" ] || { echo "폴더 없음: $DIR" >&2; exit 2; }
bad=0
while IFS= read -r f; do
  n=$(grep -cE 'dalbit_session=[A-Za-z0-9_%.-]{20,}|gAAAA[A-Za-z0-9_-]{40,}|"(sessions|setup_data)"[[:space:]]*:[[:space:]]*\{' "$f" 2>/dev/null || true)
  if [ "${n:-0}" -gt 0 ]; then echo "발견: $f ($n 줄)"; bad=1; fi
done < <(find "$DIR" -type f \( -name '*.json' -o -name '*.txt' -o -name '*.log' -o -name '*.csv' -o -name '*.md' \))
[ "$bad" = 0 ] && echo "깨끗함: $DIR"
exit "$bad"
