# 구성도 원본과 다시 만들기

이 폴더에 그림의 원본과 결과가 있습니다.
그림은 [Archify](https://github.com/tt-a1i/archify) 3.2.0 배치를 쓰는 팀 구성도 도구로 만들었습니다(출처는 [`NOTICE`](../../NOTICE)).

| 그림 | spec | 결과 | 쓰이는 문서 |
|---|---|---|---|
| 시스템 구성도 | [`spec/architecture.architecture.json`](spec/architecture.architecture.json) | [PNG](architecture.png), [HTML](architecture.html) | [아키텍처](../아키텍처.md) |
| 서비스 흐름 | [`spec/service-flow.sequence.json`](spec/service-flow.sequence.json) | [PNG](service-flow.png), [HTML](service-flow.html) | [서비스 흐름](../서비스_흐름.md) |
| AI 흐름 | [`spec/ai-flow.architecture.json`](spec/ai-flow.architecture.json) | [PNG](ai-flow.png), [HTML](ai-flow.html) | [AI 흐름](../AI_흐름.md) |

HTML은 브라우저에서 열면 확대하고 글자를 검색할 수 있습니다.

## 고치고 다시 만들기

spec의 글이나 노드 위치를 고친 뒤 `build.sh`를 실행합니다. 도구 폴더 경로를 `DIAGRAM_KIT`에 줍니다.
구성도 도구는 이 저장소에 없어 팀 밖에서는 spec과 결과만 볼 수 있습니다. 도구가 있으면 macOS, zsh, Node 20 이상, Python 3로 다시 만들 수 있습니다. 처음 실행하면 Playwright와 Chromium을 내려받습니다.

```bash
DIAGRAM_KIT=/path/to/diagram docs/diagrams/build.sh
```

`build.sh`는 PNG(3배 해상도)를 만든 뒤 마지막에 배치 검수 결과를 출력합니다. 서비스 흐름·AI 흐름은 `문제 0건`입니다. 시스템 구성도는 `선 교차: c2 × c18` 한 건이 남습니다. 민원인·가게(처리반)가 모두 한 주소 라우팅에 들어가고 웹 푸시가 둘 모두에 알림을 보내는 구조라, 민원인 회신 알림 점선이 '화면 · 조치' 선을 한 번 가로지르는 것을 피할 수 없습니다.

## README 첫 그림과 신호 계산 그림

| 그림 | 원본 | 다시 만들기 |
|---|---|---|
| README '한눈에 보기' ([`../images/overview.png`](../images/overview.png)) | [`overview.html`](overview.html) | 저장소 맨 위에서 `node docs/diagrams/render.mjs` (Playwright가 필요합니다. `cd web && npm ci`. 기본 Chromium이 없으면 `CHROME_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"`처럼 Chrome 경로를 줍니다) |
| 데이터에서 신호까지 ([신호 계산식](../신호_계산식.md)) | [`mermaid/signal.mmd`](mermaid/signal.mmd) | GitHub가 mermaid를 바로 그립니다. 문법 확인은 `sh docs/diagrams/render_mermaid.sh` (미리보기는 `preview/`, 커밋하지 않음) |

`overview.html`의 글자는 HTML에 그대로 있고 카드 위치는 `grid-row`·`grid-column`, 화살표는 파일 아래쪽 `LINKS` 목록입니다. 글꼴은 Pretendard(SIL OFL)이며 [`NOTICE`](../../NOTICE)에 적었습니다.
