#!/usr/bin/env bash
# 다른 스크립트가 source 해서 쓴다(직접 실행하지 않는다). 운영 비밀·운영 동작 값이 들어 있을 수 있는 환경 변수를 모두 지우고 AI 는 mock 으로 명령을 실행한다.
#   사용: clean_run <명령...>        예) clean_run uv run pytest -q
#   지우는 것: 운영 접속·키(SUPABASE_·DATABASE_URL·OPENAI_·ANTHROPIC_·DALBIT_·MAIL_·KMA_·SEOUL_·JEV_·AI_·WEB_PUSH_·DEMO_·ALLOW_PROD),
#            서명·세션 비밀(SESSION_ENC_KEY·INTERNAL_CRON_SECRET·STATUS_TOKEN_SECRET·DEVICE_HASH_SECRET·TEAM_DEVICE_SIGNING_SECRET),
#            운영 동작 값(APP_ENV·VERCEL*·TRUST_PROXY_HEADERS·YJ_LOCAL_DB)
CLEAN_ENV_PATTERN='^(DEMO_|WEB_PUSH_|SESSION_ENC_KEY|INTERNAL_CRON_SECRET|STATUS_TOKEN_SECRET|DEVICE_HASH_SECRET|TEAM_DEVICE_SIGNING_SECRET|SUPABASE_|OPENAI_|ANTHROPIC_|DALBIT_|DATABASE_URL|YJ_LOCAL_DB|MAIL_|KMA_|SEOUL_|JEV_|AI_|ALLOW_PROD|APP_ENV$|VERCEL|TRUST_PROXY_HEADERS)'
clean_run() {
  local u=() n
  for n in $(env | cut -d= -f1 | grep -E "$CLEAN_ENV_PATTERN"); do u+=(-u "$n"); done
  env ${u[@]+"${u[@]}"} AI_MODE=mock "$@"
}
