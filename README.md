<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="web/public/mark.svg">
    <img src="web/public/mark-light.svg" alt="달빛신호등 로고" height="96">
  </picture>
</p>

<h1 align="center">달빛신호등</h1>

<p align="center">
  달빛야장 상인회가 장사 전에 밤 민원 위험을 알고, 주민 신고에 24시간 안에 답하도록 돕는 서비스<br>
  2026 서울 야간경제 활성화 해커톤 본선 · 팀 불좀켜줄래 · 주제 02 공공 상생
</p>

<p align="center">
  <a href="https://dalbit-signal.vercel.app"><b>시연 바로가기</b></a> ·
  <a href="https://dalbit-signal.vercel.app/signal">오늘 밤 신호</a> ·
  <a href="https://dalbit-signal.vercel.app/try">셀프 체험</a> ·
  <a href="https://dalbit-signal.vercel.app/guest">둘러보기</a>
</p>

<p align="center">
  <img alt="Next.js" src="https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.168-009688?logo=fastapi&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white">
  <img alt="Vercel" src="https://img.shields.io/badge/Vercel-Seoul-000000?logo=vercel">
</p>

<p align="center">
  <img src="docs/images/tonight-signal.jpg" alt="오늘 밤 신호 화면" width="62%">
  <img src="docs/images/resident-report.jpg" alt="주민 QR 신고 화면" width="26%">
</p>

시연 화면은 로그인 없이 열립니다. 운영 화면은 '둘러보기'에서 읽기 전용으로 볼 수 있고, 처리 기능(`/ops`, `/m`)은 직원 계정이 필요합니다.

## 한눈에 보기

![달빛신호등 한눈에 보기: 오늘 밤 신호의 계산과, 주민 신고가 AI 판정·가게 조치·당번 승인을 거쳐 회신되는 흐름](docs/images/overview.png)

위쪽은 서울 열린데이터로 구역별 민원 위험을 미리 알리는 '오늘 밤 신호'(정해진 계산식)이고, 아래쪽은 주민 신고가 회신까지 가는 길입니다. 범례에 'AI가 하는 일'로 표시한 칸이 AI(신고 분류 모델 Jev, 회신 초안 gpt-6-luna)의 몫이며, 회신은 당번이 승인해야 나갑니다.

## 무엇을 하나요

서울 옥외영업 민원은 2023년 1월~2026년 8월에 2만5,510건이었습니다(출처: 서울시의회 황인구 의원실 자료(서울시 제출), 뉴스핌 2026.11.13). 지금은 민원이 생긴 뒤에야 처리합니다. 달빛신호등은 네 가지 기능으로 이 순서를 앞당깁니다.

- **오늘 밤 신호**: 18시~06시(서울시 야간경제 시간, 12칸)의 민원 위험을 구역별로 초록·노랑·빨강으로 미리 보여 주고, 계산식과 입력값을 화면에 공개합니다.
  - 근거: 서울형 야간경제는 18시~익일 06시입니다(서울시 보도자료 2026-08-20, https://www.seoul.go.kr/news/news_report.do?nttNo=464267). 18~24시는 야장 영업 시간이고 00~06시는 마감 정리·귀가 시간입니다. 달빛야장 건대 시범운영은 18~24시였습니다.
- **주민 QR 신고**: 앱 설치 없이 골목 QR로 신고합니다. 접수증이 바로 나오고, 4개 언어(한·영·중·일)를 받습니다.
- **가게·당번 처리**: 가게가 열람·조치하고, 당번이 AI 초안을 고쳐 승인하면 주민 화면에 회신이 뜹니다.
- **기한 추적**: 열람 30분, 조치 120분(긴급은 10분·30분). 24시간은 상인회가 정한 팀 제안값이며 법정 처리기한이 아닙니다. 답하지 못하면 자치구 담당자에게 처리 기록을 전달하는 서비스 안의 알림이고, 공식 이첩이 아닙니다.

## 구성

<a href="docs/아키텍처.md"><img src="docs/diagrams/architecture.png" alt="시스템 구성도" width="100%"></a>

브라우저 → Vercel 서울(Next.js + FastAPI, 한 주소) → Supabase(PostgreSQL 17, PostGIS, pg_cron). 그림을 누르면 버전과 설명이 나옵니다. 쓰는 자료는 서울 열린데이터광장(실시간 인구·도시데이터, S-DoT 소음(지금은 11월 시간대 평균 파일, 실시간 API 연결은 다음 단계), 생활인구, 음식점 인허가)과 기상청 단기예보입니다.

## 문서

| 문서 | 내용 |
|---|---|
| [아키텍처](docs/아키텍처.md) | 구성도, 기술 버전, 정기 작업, 폴더 |
| [서비스 흐름](docs/서비스_흐름.md) | 신고에서 회신·인계까지 단계별 기한과 권한 |
| [AI 흐름](docs/AI_흐름.md) | 판정, 확인, 초안, 승인과 비용 상한, 평가 |
| [신호 계산식](docs/신호_계산식.md) | 점수 계산과 가중치의 근거 |
| [데이터와 외부 API](docs/데이터_외부API.md) | 서울 열린데이터, 기상청, 카카오, AI |
| [검증 범위와 다음 단계](docs/검증과_다음단계.md) | 시험 결과, 시연 자료의 성격, 다음 단계 |
| [로컬 실행](docs/로컬_실행.md) | Windows·macOS에서 실행하는 방법 |
| [보안 검사](docs/보안검사.md) | 비밀값 검사와 보안 점검 |
| [운영 문서](docs/운영/) | AI 운영, 백엔드 운영, 성능 결과, 수집 한도 |
| [사전 개발 기록](docs/사전개발_기록.md) | 본선 전에 만든 코드와 자료의 범위 |

## 검증 범위와 다음 단계

- 운영 주소에서 화면 시험 136개와 API 시험 80개를 통과했고, 서버 단위·통합 시험 562개도 통과했습니다(12/18).
- 시연 화면의 신고는 대부분 기능 확인용 가상 신고이며 화면에 표시합니다.
- 실물 휴대폰·LTE 시험과, 신호가 실제 민원을 얼마나 맞히는지는 운영 단계에서 검증합니다. 가중치의 근거는 [신호 계산식](docs/신호_계산식.md)에 있습니다.

자세한 내용은 [검증 범위와 다음 단계](docs/검증과_다음단계.md)에 있습니다.

## 사전 개발 공개

본선 전에 만든 코드와 모은 데이터의 범위는 [사전 개발 기록](docs/사전개발_기록.md)에 밝혔습니다. 운영에 배포한 기준 커밋에는 태그 `deployed-2026-12-18`을 붙였습니다.

## 보안

비밀값은 저장소에 없고, 전체 이력을 gitleaks로 검사해 노출 0건을 확인했습니다(12/18 기준). 코드 보안 감사 결과는 [보안 검사](docs/보안검사.md)에 있습니다.

## 팀

팀 불좀켜줄래(5명)

| 이름 | 역할 | 맡은 일 |
|---|---|---|
| 신주용 (대표) | AI·데이터 | 신호 계산, AI 기능, 열린데이터 결합 |
| 이정인 | 백엔드·DB | 데이터 수집과 적재, 리포트 지표 |
| 채수아 | 클라우드·인프라 | 배포, 외부 API 연동 |
| 박상명 | 기획·프론트엔드 | 화면 설계, 시연, 사업화 |
| 김규진 | 백엔드·DB | 서비스 구조, 신고·처리 흐름 |

구성도 도구와 로고의 출처는 [NOTICE](NOTICE)에 있습니다.
