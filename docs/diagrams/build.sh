#!/bin/zsh
# 구성도 3장을 spec에서 다시 만든다. 사용: DIAGRAM_KIT=<구성도 도구 폴더> docs/diagrams/build.sh
set -eu
KIT=${DIAGRAM_KIT:?DIAGRAM_KIT 에 구성도 도구 폴더(diagram.sh 가 있는 곳)를 지정하세요}
HERE=${0:A:h}
zsh "$KIT/diagram.sh" "$HERE/spec/architecture.architecture.json" architecture "$HERE" api
zsh "$KIT/diagram.sh" "$HERE/spec/service-flow.sequence.json" sequence "$HERE" api 1.3
zsh "$KIT/diagram.sh" "$HERE/spec/ai-flow.architecture.json" architecture "$HERE" jev
