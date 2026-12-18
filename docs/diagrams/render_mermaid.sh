#!/bin/sh
# mermaid 원본(docs/diagrams/mermaid/*.mmd)이 문법 오류 없이 그려지는지 확인하고 미리보기 PNG를 만든다.
# 사용: sh docs/diagrams/render_mermaid.sh   (미리보기: docs/diagrams/preview/*.png, 저장소에는 올리지 않아도 된다)
set -e
cd "$(dirname "$0")"
mkdir -p preview
echo '{"args":["--no-sandbox"]}' > preview/.pptr.json
for f in mermaid/*.mmd; do
  n=$(basename "$f" .mmd)
  npx -y @mermaid-js/mermaid-cli -p preview/.pptr.json -i "$f" -o "preview/$n.png" -s 2 -b white
done
