import type { S } from "./labels";

// Keep staff-only dictionaries out of the resident QR entry chunk.
export const areas = {
  "seongsu-cafe": "성수카페거리",
  kondae: "건대입구역",
  sadang: "사당역",
  garosu: "가로수길",
  changdong: "창동",
  "yj-kondae-mat": "건대맛의거리",
  "yj-sadang-orak": "사당오락",
  "yj-sadang1": "사당1동",
  "yj-serosu": "세로수길",
  "yj-changdong-st": "창동상점가",
  "yj-sangbong": "상봉",
} satisfies Record<S["AreaId"], string>;
export type YajangId = Extract<S["AreaId"], `yj-${string}`>;
export const isYajang = (id: S["AreaId"]): id is YajangId => id.startsWith("yj-");

// 공개 대응표와 목 자료용. 실제 신호의 인구 출처는 응답을 따른다.
export const yajangSources = {
  "yj-kondae-mat": "건대입구역",
  "yj-sadang-orak": "사당역",
  "yj-sadang1": "사당역",
  "yj-serosu": "가로수길",
  "yj-changdong-st": "창동 신경제 중심지",
  "yj-sangbong": null,
} satisfies Record<YajangId, string | null>;
export const areaOptions = { ...areas, all: "전체 상권" };
// 1기 상권은 구역이 상권 하나뿐이라 DB 구역 이름이 상권 DB 이름과 같다. 화면에서는 상권 표시 이름으로 통일한다.
const yajangDbNames: Record<string, string> = {
  // 정식 이름(0096 적용 뒤)과 띄어 쓴 옛 이름(적용 전)을 모두 받는다.
  "건대맛의거리": areas["yj-kondae-mat"],
  "사당오락달빛야장": areas["yj-sadang-orak"],
  "사당1동먹자골목": areas["yj-sadang1"],
  세로수길: areas["yj-serosu"],
  "창동역상점가": areas["yj-changdong-st"],
  "상봉먹자골목": areas["yj-sangbong"],
  "건대 맛의거리": areas["yj-kondae-mat"],
  "사당오락 달빛야장": areas["yj-sadang-orak"],
  "사당1동 먹자골목": areas["yj-sadang1"],
  "창동역 상점가": areas["yj-changdong-st"],
  "상봉 먹자골목": areas["yj-sangbong"],
};
export const shortZone = (name: string) =>
  yajangDbNames[name] ??
  name.replace(/^창동 신경제 중심지 /, `${areas.changdong} `);
// 지도·신호표 칸 머리: "N구역"이 있으면 그것, 1기처럼 구역이 하나뿐이면 "1구역".
export const zoneNo = (name: string) =>
  name.match(/\d+구역$/)?.[0] ?? (name in yajangDbNames ? "1구역" : shortZone(name));
export const axes = { population: "인구", residential: "주거", noise: "소음" };
// The public API and the contract fixture use different provider prefixes.
export function aiServiceName(name: string) {
  const jev = /^(?:Jev )?jev[ -](\d+(?:\.\d+)+)(?: \(TypeSafe\))?$/i.exec(name);
  if (jev) return `Jev ${jev[1]} (TypeSafe)`;
  if (/^(?:OpenAI )?gpt-6-luna(?: \(OpenAI\))?$/i.test(name))
    return "GPT-6 luna (OpenAI)";
  return name;
}
export const systems: Record<string, string> = {
  ppltn: "실시간 인구",
  citydata: "도시 데이터",
  sdot: "소음 센서",
  kma: "기상청",
  live: "실시간",
  recorded: "녹화",
  mock: "목 자료",
  fail: "실패 시험",
  off: "꺼짐",
  demo: "시험",
  normal: "일반",
  "dalbit-forecast-15": "15시 예보",
  "dalbit-purge": "지난 시험 자료 정리",
  "dalbit-cron-purge": "예약 실행 기록 정리",
  "dalbit-signal-live": "실시간 신호 계산",
  "dalbit-deadlines": "기한 점검",
  "dalbit-push": "알림 발송",
  "dalbit-roster": "상생지원단 교대",
  "dalbit-collect": "자료 수집",
  "dalbit-classify": "분류",
  "dalbit-classify-pending": "미분류 처리",
  "dalbit-signal": "신호 계산",
  "dalbit-signals": "신호 계산",
  "dalbit-daily-15": "15시 예보",
  succeeded: "성공",
  failed: "실패",
  running: "실행 중",
};
export const forecast = {
  forecast: "서울시 예측",
  typical_weekday: "평소 기준(같은 요일)",
  typical_all: "모은 밤 평균",
  none: "자료 없음",
};
export const noise = {
  live: "실시간 센서",
  weekly_file: "주간 평균, 실시간 아님",
  none: "소음 센서 없음(축 제외)",
};

// 상권 고르기 묶음. 달빛야장 1기 6곳을 서울시 실시간 장소 5곳과 섞지 않는다(스위치 꺼짐이면 6곳이 없어 묶음을 안 그린다).
export const areaGroup = (v: string) =>
  v === "all" ? "" : v.startsWith("yj-") ? "달빛야장 1기" : "실시간 데이터 상권";
export const groupNotes: Record<string, string> = {
  "실시간 데이터 상권": "서울시 실시간 인구 자료가 있는 곳",
  "달빛야장 1기": "서울시 선정 6곳 · 옆 실시간 상권 자료로 계산",
};
const tone = (v: string) =>
  v === "all" ? undefined : v.startsWith("yj-") ? "yj" : "live";
// 1기 항목 옆에 작게 보이는 자료 출처.
export const areaHint = (v: string) =>
  v in yajangSources
    ? (yajangSources[v as YajangId]
        ? `${yajangSources[v as YajangId]} 자료`
        : "평소 패턴 · 실시간 아님")
    : undefined;
export const areaTag = (v: string) => (v.startsWith("yj-") ? "1기" : undefined);
// 자료 정상 배지 옆에 붙는 자료 종류.
export const areaSource = (v: string) =>
  v in yajangSources
    ? (yajangSources[v as YajangId]
        ? `옆 상권 자료(${yajangSources[v as YajangId]})`
        : "평소 패턴 · 실시간 아님")
    : v === "all"
      ? undefined
      : "서울시 실시간 자료";
// Select에 펼쳐 넣는 묶음 속성. 1기가 없으면(스위치 꺼짐) 묶음을 그리지 않는다.
export const areaGroups = (options: readonly string[]) =>
  options.some((v) => v.startsWith("yj-"))
    ? { groups: areaGroup, groupNotes, tones: tone, hints: areaHint, tags: areaTag }
    : undefined;

// 운영 현황 지표 제목: 상권을 골랐으면 그 상권 이름, 전체 합계 보기(또는 상권 미선택)일 때만 "전체 상권 N곳 합계".
export const metricsScope = (area: string, whole: boolean) => (area === "all" || whole ? "all" : area);
export const metricsTitle = (scope: string, areaCount: number | undefined, days: number | undefined) => {
  const name = scope === "all" ? (areaCount === undefined ? "전체 상권" : `전체 상권 ${areaCount}곳 합계`) : ((areaOptions as Record<string, string>)[scope] ?? scope);
  return days === undefined ? `지표 · ${name}` : `지표 · ${name} · 최근 ${days}일`;
};

/** 밤 칸(18~02시 순서) 중 지금보다 앞선 칸인지. 밤이 끝난 새벽(02시 이후~06시 전)이면 전부 지난 칸. */
export const isPastHour = (hours: number[], now: number | undefined, hour: number) => {
  if (now == null) return false;
  const at = hours.indexOf(now);
  if (at >= 0) return hours.indexOf(hour) < at;
  return now < 6 && hours.includes(hour);
};
// 예약 호출(pg_cron → API)의 HTTP 결과 요약. 작업이 SQL로는 성공이어도 호출이 401이면 ok=0이다. 키가 없으면(0108 전 DB) null.
export function cronSummary(c?: { window_min: number; total: number; ok: number; purge_failed: boolean }) {
  if (!c) return null;
  return {
    text: `최근 ${c.window_min}분 내부 호출 ${c.total}건 중 성공 ${c.ok}건`,
    warn: c.ok === 0 && c.total >= 3,
    purge: c.purge_failed,
  };
}
