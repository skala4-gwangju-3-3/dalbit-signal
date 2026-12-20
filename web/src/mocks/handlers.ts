import { http, HttpResponse, delay } from "msw";
import raw from "./fixtures.json";
import type { S } from "../lib/labels";
import { areas, isYajang, yajangSources } from "../lib/ops-labels";
import { load, store } from "../lib/time";
const { routes, responses, files } = raw as unknown as {
  routes: { path: string; method: string; id: string; roles: string[] }[];
  responses: {
    operationId: string;
    scenario: string;
    status: number;
    file: string | null;
  }[];
  files: Record<string, unknown>;
};
const fixture = <K extends keyof S>(name: string) =>
  structuredClone(files[name + ".json"]) as S[K];
const json = (value: unknown, status = 200, headers?: HeadersInit) =>
  HttpResponse.json(value as object, { status, headers });
const fail = (n: number) =>
  json(
    files[`error_${n}.json`],
    n,
    n === 429 ? { "Retry-After": "120" } : undefined,
  );
// ?mock=yajang: 운영 계정에 달빛야장 1기 6곳을 더해 상권 목록·빈 화면을 눈으로 확인한다(민원 0건).
const yjIds = Object.keys(yajangSources) as (keyof typeof yajangSources)[];
const withYajang = <T extends { area_ids: S["AreaId"][] }>(me: T, sc: string) => {
  if (sc === "yajang")
    for (const id of yjIds) if (!me.area_ids.includes(id)) me.area_ids.push(id);
  return me;
};
const yajangAreas = (list: S["AreaList"]) => {
  const base = list.areas[0];
  for (const id of yjIds)
    list.areas.push({
      ...structuredClone(base),
      id,
      name: areas[id],
      poi_code: null,
      zones: base.zones.map((z, i) => ({
        ...structuredClone(z),
        id: `${id}-${i + 1}`,
        name: `${areas[id]} ${i + 1}구역`,
        qr_token: null,
      })),
    } as S["AreaList"]["areas"][number]);
  return list;
};
const stateKey = "dalbit.mock.reports";
// 둘러보기 역할은 /guest에서 고른 값을 따른다(시험용 목; 없으면 운영).
const guestMe = () => ({
  ...fixture<"Me">("me_ops"),
  role: load<S["Role"]>("dalbit.mock.guest", "ops"),
  display_name: "둘러보기(보기 전용)",
  read_only: true,
});
function initial() {
  return fixture<"ReportList">("reports_list").items.map((row) => ({
    ...fixture<"ReportDetail">("report_detail"),
    ...row,
  }));
}
function bucket(r: S["ReportCore"]) {
  return ["replied", "hidden", "escalated"].includes(r.status)
    ? "done"
    : r.needs_review
      ? "review"
      : r.status === "resolved"
        ? "awaiting_reply"
        : "open";
}
function view(r: S["ReportDetail"]) {
  const p = fixture<"PublicReportStatus">("public_report_received");
  const reply = r.replies.approved.at(-1);
  p.emergency_notice = r.emergency_notice;
  p.public_code = r.public_code;
  p.zone_name = r.zone_name;
  p.status = r.status;
  p.demo_shift_min = r.demo_shift_min;
  p.is_demo_case = r.is_demo_case;
  p.feedback_score = r.feedback_score ?? null;
  p.step =
    r.status === "replied"
      ? "replied"
      : r.status === "resolved"
        ? "resolved"
        : r.status === "acked"
          ? "acked"
          : "received";
  p.steps.forEach((s, i) => {
    if (i <= p.steps.findIndex((x) => x.key === p.step))
      s.done_at = r.events.find((e) => e.type === s.key)?.at ?? r.created_at;
  });
  p.timeline = p.steps.flatMap((s) =>
    s.done_at ? [{ kind: s.key, at: s.done_at }] : [],
  );
  if (r.status === "escalated" || r.status === "hidden")
    p.timeline.push({ kind: r.status, at: r.updated_at });
  if (reply) p.reply = reply;
  p.feedback_allowed = !!reply && !p.feedback_score;
  // 지자체 이관 뒤에도 최종 회신이 올 수 있어 멈추지 않는다(시험용 목은 3초).
  if (bucket(r) === "done")
    p.poll_after_ms = r.status === "escalated" ? 3000 : 0;
  return p;
}
const transitions: Record<string, S["ReportEvent"]["type"]> = {
  ackReport: "acked",
  resolveReport: "resolved",
  undoReportAction: "undone",
  reassignReport: "reassigned",
  maskReportText: "masked",
  approveReply: "replied",
  escalateReport: "escalated",
  hideReport: "hidden",
  demoAgeReport: "demo_aged",
};
const contractHandlers = routes.map(({ path, method, id, roles }) =>
  http[method === "get" ? "get" : "post"](
    "*" + path,
    async ({ request, params }) => {
      const browser = typeof window !== "undefined";
      const page = browser ? location : new URL(request.url);
      const q = new URL(request.url).searchParams;
      let sc =
        new URLSearchParams(page.search).get("mock") ||
        (browser && localStorage.getItem("dalbit.mock")) ||
        "default";
      const staff = !roles.includes("public");
      const post = method === "post";
      await delay(sc === "slow" ? 3000 : 80 + Math.floor(Math.random() * 121));
      if (sc === "offline" || (sc === "offline_send" && post))
        return HttpResponse.error();
      if (sc === "error" || (sc === "error_send" && post)) return fail(500);
      // ?mock=slow_error: 쓰기 요청이 1.5초 뒤 500으로 실패한다(요청 중에 창을 닫는 경우를 시험한다).
      if (sc === "slow_error" && post) {
        await delay(1500);
        return fail(500);
      }
      if (sc === "ratelimit" && post) return fail(429);
      if (sc === "unauth" && staff) return fail(401);
      if (
        (staff &&
          post &&
          request.headers.get("X-Requested-With") !== "dalbit-web") ||
        sc === "denied"
      )
        return fail(403);
      if (q.has("wi_congest")) sc = "what_if";
      if (load<string>("dalbit.mock.role", "") === "guest") {
        if (id === "getMe") return json(withYajang(guestMe(), sc));
        if (staff && post && id !== "logout" && id !== "login") return fail(403);
        if (id === "listAreas") {
          const list = fixture<"AreaList">("areas");
          for (const area of list.areas)
            for (const zone of area.zones) zone.qr_token = null;
          return json(sc === "yajang" ? yajangAreas(list) : list);
        }
      }
      if (q.get("preview") === "true") sc = "preview";
      const reportEnabled = [
        "enabled",
        "unchecked",
        "report_404",
        "report_error",
      ].includes(sc);
      if (id === "getMonthlyReport") {
        if (!reportEnabled || sc === "report_404") return fail(404);
        if (sc === "report_error") return fail(500);
        const report = fixture<"PeriodReport">("period_report");
        report.narrative = `민원 ${report.metrics.received}건을 접수했습니다.`;
        report.narrative_checked = sc === "enabled";
        return json(report);
      }
      const choices = responses.filter((r) => r.operationId === id);
      const match =
        choices.find((r) => r.scenario === sc) ??
        choices.find((r) => r.scenario === "default")!;
      const data = match.file ? structuredClone(files[match.file]) : null;
      if (match.status >= 400) return json(data, match.status);
      const body = (
        post &&
        request.headers.get("content-type")?.includes("application/json")
          ? JSON.parse((await request.text()) || "{}")
          : {}
      ) as S["LoginRequest"] &
        S["FeedbackRequest"] &
        S["DemoAgeRequest"] &
        S["ResolveRequest"] &
        S["ReplyRequest"] &
        Required<S["ReassignRequest"]> &
        S["MaskRequest"] &
        S["SandboxStepRequest"] &
        S["CreateReportRequest"];
      const rows = load<S["ReportDetail"][]>(stateKey, initial());
      const r = rows.find(
        (row) => row.id === params.id || row.public_code === params.public_code,
      );
      const persist = () => store(stateKey, rows);
      // ?mock=mail: 회신 메일 켜짐. 직원 상세에는 메일 신청 민원처럼 보낸 메일 1통을 붙인다.
      if (sc === "mail" && r) r.reply_mail = { sent: 1, pending: 0, failed: 0 };
      if (id === "login" || id === "getMe") {
        const role =
          id === "login"
            ? ((["gu", "ops", "merchant"] as const).find((x) =>
                body.email.startsWith(x),
              ) ?? "duty")
            : ["gu", "merchant", "ops", "duty"].includes(sc)
              ? (sc as S["Role"])
              : load<S["Role"]>(
                  "dalbit.mock.role",
                  page.pathname.startsWith("/ops") ? "ops" : "duty",
                );
        if (id === "login") store("dalbit.mock.role", role);
        const me = fixture<"Me">("me_" + (role === "gu" ? "ops" : role));
        me.role = role;
        me.features.report_narrative = reportEnabled;
        if (role === "gu") me.display_name = "지자체 담당자";
        if (sc === "long") {
          me.display_name = "성수 뚝섬 서울숲 밤마실 카페 본점과 별관 담당";
          me.store_name = "성수 뚝섬 서울숲 밤마실 카페 본점과 별관".repeat(3);
        }
        if (sc === "disabled")
          for (const k of Object.keys(me.features))
            Object.assign(me.features, { [k]: false });
        return json(withYajang(me, sc));
      }
      if (id === "listAreas" && sc === "yajang")
        return json(yajangAreas(data as S["AreaList"]));
      if (id === "getPublicConfig" && sc === "yajang")
        (data as S["PublicConfig"]).features.yajang = true;
      if (id === "getPublicConfig" && sc === "mail")
        (data as S["PublicConfig"]).features.reply_email = true;
      if (id === "readNotification")
        store("dalbit.mock.read", [
          ...load<number[]>("dalbit.mock.read", []),
          Number(params.nid),
        ]);
      if (id === "listNotifications") {
        const list = data as S["NotificationList"];
        // 시험용: localStorage "dalbit.mock.extra"(JSON 배열 [{kind,count?,report?}])에 넣은 만큼 새 알림이 더 온다.
        const extra = load<{ kind: S["Notification"]["kind"]; count?: number; report?: boolean }[]>("dalbit.mock.extra", []);
        extra.forEach((e, i) =>
          list.items.unshift({
            ...structuredClone(list.items[0]),
            id: 9000 + i,
            kind: e.kind,
            count: e.count ?? null,
            report_id: e.report === false ? null : list.items[0].report_id,
            read_at: null,
            created_at: list.server_time,
          }),
        );
        const read = load<number[]>("dalbit.mock.read", []);
        list.items.forEach((n) => {
          if (read.includes(n.id)) n.read_at = list.server_time;
        });
        list.unread = list.items.filter((n) => !n.read_at).length;
      }
      if (id === "logout") store("dalbit.mock.role");
      if (id === "getPublicZone" && ["closed", "empty"].includes(sc))
        (data as S["PublicZone"]).accepting = false;
      if (id === "createReport") {
        const key = request.headers.get("Idempotency-Key");
        if (!key) return json(files["error_422_text.json"], 422);
        const prior = load<S["CreateReportResponse"] | null>(
          "dalbit.mock." + key,
          null,
        );
        if (prior) return json(prior, 201);
        const receipt = data as S["CreateReportResponse"];
        if (sc === "mail" && body.reply_email) receipt.reply_mail = true;
        const row = initial()[0];
        if (receipt.emergency_notice) {
          row.id = crypto.randomUUID();
          row.public_code = receipt.public_code;
          row.emergency_notice = true;
          row.urgency = "urgent";
          row.category = "safety";
        }
        const index = rows.findIndex((i) => i.public_code === row.public_code);
        if (index >= 0) rows.splice(index, 1);
        rows.unshift(row);
        persist();
        store("dalbit.mock." + key, data);
      }
      if (id === "getPublicReport" && sc !== "escalated" && sc !== "replied") {
        if (
          !r ||
          !q.get("t") ||
          sc === "empty" ||
          (r.demo_status_path
            ? new URL(r.demo_status_path, "http://localhost").searchParams.get(
                "t",
              )
            : fixture<"CreateReportResponse">(
                r.emergency_notice
                  ? "create_report_201_emergency"
                  : "create_report_201",
              ).status_token) !== q.get("t")
        )
          return fail(404);
        const etag = `"${r.updated_at}-${r.feedback_score}"`;
        if (request.headers.get("If-None-Match") === etag)
          return new HttpResponse(null, { status: 304 });
        const body = view(r);
        // ?mock=clock: 실제 API처럼 200에는 지금의 server_time을 싣고, ETag는 server_time과 상관없다(이후 304).
        if (sc === "clock") {
          const t0 = load<number>("dalbit.mock.clock0", 0) || Date.now();
          store("dalbit.mock.clock0", t0);
          body.server_time = new Date().toISOString();
          body.reply_due_at = new Date(t0 + 86400000).toISOString();
        }
        return json(body, 200, { ETag: etag });
      }
      if (id === "sendFeedback" && r) {
        r.feedback_score = body.score;
        persist();
      }
      if (id === "listReports" && sc !== "empty") {
        const list = data as S["ReportList"];
        if (!page.pathname.startsWith("/ops")) list.poll_after_ms = 3000;
        const tab = q.get("tab");
        const zone = q.get("zone");
        let items = rows.filter(
          (i) =>
            (!zone || zone === i.zone_id) &&
            (!q.get("status") || q.get("status") === i.status) &&
            (!tab || tab === "all" || bucket(i) === tab),
        );
        // 실제 API처럼 limit(최대 200)에서 자르고, counts는 자르기 전 전체 수를 준다.
        const total =
          sc === "many" ? 1001 : sc === "capped" ? 322 : sc === "large" ? 200 : 0;
        if (total)
          items = Array.from({ length: total }, (_, i) =>
            i === 0
              ? rows[0]
              : { ...rows[0], id: String(i), public_code: "SS2-" + i },
          );
        items = items.slice(0, Math.min(Number(q.get("limit") ?? 200), 200));
        if (sc === "long" && items.length) items[0].summary_ko = "긴민원내용".repeat(100);
        list.items = items;
        list.counts = {
          review: 0,
          open: 0,
          awaiting_reply: 0,
          done: 0,
          all: rows.length,
        };
        rows.forEach((i) => list.counts[bucket(i)]++);
        if (total) list.counts.all = total;
        if (sc === "many" || sc === "capped") list.counts.open = total;
        if (q.has("since"))
          list.removed_ids = rows
            .filter((i) => !items.includes(i))
            .map((i) => i.id);
        return json(list);
      }
      // ?mock=foreign: 외국어 민원에 서버 초안(회신 글·한국어 회신)이 있는 상태
      if (sc === "foreign" && r && !r.replies.draft)
        r.replies.draft = {
          text: "Hello, we are checking.",
          lang: "en",
          text_ko: "안녕하세요, 확인 중입니다.",
          source: "template",
          created_at: r.created_at,
        };
      if (sc === "foreign" && r) r.lang = "en";
      if (id === "getReport") return r ? json(r) : fail(404);
      if (id === "demoReset") store(stateKey);
      if (id === "createReplyDraft" && r) {
        r.replies.draft = data as S["ReplyDraft"];
        persist();
      }
      if (transitions[id] && r) {
        let type = transitions[id];
        const at = new Date(
          Math.max(Date.now(), Date.parse(r.updated_at) + 1),
        ).toISOString();
        const previous = structuredClone(r);
        if (id === "demoAgeReport") {
          r.demo_shift_min = body.minutes;
          r.status = body.minutes === 1441 ? "escalated" : "acked";
          r.deadlines.reply.remaining_s = 86400 - body.minutes * 60;
          r.deadlines.reply.state =
            body.minutes === 1441 ? "overdue" : body.minutes ? "warn" : "ok";
          if (!body.minutes) type = "demo_reverted";
        } else if (id === "undoReportAction") {
          const old = load<S["ReportDetail"] | null>("undo." + r.id, null);
          if (!old || !r.undo_until || Date.parse(r.undo_until) < Date.now())
            return fail(409);
          Object.assign(r, old, { undo_until: null });
        } else if (id === "ackReport" || id === "resolveReport") {
          store("undo." + r.id, previous);
          r.undo_until = new Date(Date.now() + 10000).toISOString();
          r.status = id === "ackReport" ? "acked" : "resolved";
          const d = r.status === "acked" ? r.deadlines.ack : r.deadlines.action;
          d.state = "done";
          d.done_at = at;
          r.needs_review = false;
          if (r.status === "resolved") {
            r.resolve_code = body.code;
            r.resolve_memo = body.memo;
          }
        } else if (id === "approveReply") {
          if (body.kind === "final") {
            r.status = "replied";
            r.deadlines.reply.state = "done";
            r.deadlines.reply.done_at = at;
          } else type = "progress_replied";
          r.replies.approved.push({ ...body, approved_at: at, lang: r.lang });
          r.replies.draft = null;
          r.undo_until = null;
        } else if (id === "reassignReport") {
          Object.assign(r, {
            category: body.category,
            urgency: body.urgency,
            summary_ko: body.summary_ko,
            ai_source: "human",
            needs_review: false,
          });
          r.stores = fixture<"AreaList">("areas")
            .areas.flatMap((a) => a.stores)
            .filter((s) => body.store_ids.includes(s.id));
        } else if (id === "maskReportText") {
          const { start, end } = body.spans[0];
          const chars = Array.from(r.text_masked ?? "");
          chars.splice(start, end - start, "[가림]");
          r.text_masked = chars.join("");
        } else r.status = id === "hideReport" ? "hidden" : "escalated";
        r.updated_at = at;
        r.events.push({ type, id: Date.now(), at, actor_role: "duty" });
        persist();
        return json(r);
      }
      if (sc === "empty" && data && typeof data === "object")
        for (const [k, v] of Object.entries(data))
          if (Array.isArray(v)) Object.assign(data, { [k]: [] });
      if (
        id === "getMetricsSummary" &&
        (sc === "empty" || q.get("include_synthetic") === "false")
      ) {
        const metrics = data as S["MetricsSummary"];
        metrics.received = 0;
        metrics.first_reply_min.n = 0;
        metrics.by_category = [];
        metrics.by_hour = [];
        metrics.hotspots = [];
        for (const ratio of [
          metrics.processed,
          metrics.reply_within_24h,
          metrics.action_completion,
        ])
          if (ratio) ratio.num = ratio.den = 0;
      }
      if (id === "getMetricsSummary" && q.get("area")) {
        // 상권별 값: 상권 id로 정해지는 고정 비율로 줄여 상권마다 다르게 보인다(목 전용).
        const metrics = data as S["MetricsSummary"];
        const seed = Array.from(q.get("area")!).reduce((n, c) => n + c.charCodeAt(0), 0);
        const f = 0.06 + (seed % 7) * 0.02;
        const cut = (n: number) => Math.round(n * f);
        const ratio = (r: { num: number; den: number }, shift: number) => {
          r.den = cut(r.den);
          r.num = Math.min(r.den, Math.round(r.den * (0.4 + ((seed + shift) % 6) * 0.09)));
        };
        metrics.received = cut(metrics.received);
        metrics.first_reply_min.n = cut(metrics.first_reply_min.n);
        if (metrics.first_reply_min.p50 != null) metrics.first_reply_min.p50 = Math.round((metrics.first_reply_min.p50 * (0.5 + (seed % 5) * 0.3)) * 10) / 10;
        for (const c of metrics.by_category) c.count = cut(c.count);
        for (const h of metrics.by_hour) h.count = cut(h.count);
        metrics.hotspots = metrics.hotspots.filter((_, i) => i < seed % 3);
        ratio(metrics.processed, 1);
        ratio(metrics.reply_within_24h, 2);
        if (metrics.action_completion) ratio(metrics.action_completion, 3);
      }
      if (id === "getSignalBoard" || id === "getPublicSignal") {
        const signal = data as S["PublicSignal"] | S["SignalBoard"];
        signal.pop_mode = "live";
        signal.pop_source_name = null;
        signal.pop_note = null;
        if (sc === "stale" || sc === "replay") signal.freshness = sc;
      }
      if (id === "getPublicSignal") {
        const area = q.get("area") as S["AreaId"];
        if (!Object.hasOwn(areas, area)) return fail(400);
        const signal = data as S["PublicSignal"];
        signal.area_id = area;
        signal.area_name = area === "changdong" ? "창동 신경제 중심지" : areas[area];
        if (isYajang(area)) {
          if (sc !== "yajang") return fail(404);
          const source = yajangSources[area];
          signal.pop_mode = source ? "borrowed" : "pattern";
          signal.pop_source_name = source;
          signal.pop_note = source
            ? `서울시는 골목 단위 실시간 인구를 주지 않아요. 가장 가까운 관측 장소 ${source}의 값을 써요.`
            : "서울시 실시간 인구 121곳에 이 골목이 없고 가까운 유동인구 센서도 없어요. 그래서 11월 생활인구로 같은 요일·같은 시간의 평소 수준을 보여 드려요. 이 동네 안에서 이 시간대는 평소 보통이에요.";
          // 평소 패턴은 신호 계산에 넣지 않는다: 인구 축은 결측(기존 '인구 자료 없음' 경로), 빌려 쓰는 곳만 출처를 붙인다.
          signal.reason = source
            ? signal.reason?.replace("인구 '보통'", `인구 '보통'(${source} 값)`)
            : signal.reason?.replace(/인구 '[^']*'[^·]*/, "인구 자료 없음 ");
          if (!source) {
            signal.freshness = "missing";
            signal.fetched_at = signal.data_time = null;
          }
        }
      }
      return match.status === 204
        ? new HttpResponse(null, { status: 204 })
        : json(data, match.status);
    },
  ),
);

// The development worker owns the root scope; never replace it with a real push registration.
export const handlers = [
  http.post("*/api/v1/auth/guest", async ({ request }) => {
    const body = (await request.json().catch(() => null)) as { role?: S["Role"] } | null;
    store("dalbit.mock.guest", body?.role ?? "ops");
    store("dalbit.mock.role", "guest");
    return json(guestMe());
  }),
  http.get("*/api/v1/public/push/config", () =>
    // 시험용: localStorage "dalbit.mock.push"가 "on"이면 직원 화면에 알림 켜기 칸이 보인다.
    typeof localStorage !== "undefined" && localStorage.getItem("dalbit.mock.push") === "on"
      ? json({ enabled: true, vapid_public_key: "mock-key" })
      : json({ enabled: false, vapid_public_key: null }),
  ),
  http.get("*/api/v1/duty/now", () => {
    const me = fixture<"Me">("me_ops");
    return json({
      server_time: me.server_time,
      items: fixture<"AreaList">("areas").areas
        .filter((a) => me.area_ids.includes(a.id))
        .map((a) => ({
          area_id: a.id,
          area_name: a.name,
          roster_used: false,
          current: null,
          next: null,
          gaps: [],
          me_on_duty: "none",
        })),
    });
  }),
  http.get("*/api/v1/duty/roster", ({ request }) => json({
    ...Object.fromEntries(new URL(request.url).searchParams), items: [], people: [],
    server_time: fixture<"Me">("me_ops").server_time,
  })),
  http.get("*/api/v1/ops/brief", () => json({ text: "목 자료 · 야간 상권 현황", url: "/ops", generated_at: fixture<"Me">("me_ops").server_time })),
  ...contractHandlers,
];
