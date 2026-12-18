"""가상 신고 보충 SQL 만들기(운영 초기화 없이 새 행만 넣을 때). 실행: cd api && python ../scripts/gen_synth_topup_sql.py > ../supabase/ops/synth_topup_20261219.sql
행은 코드로 고정(씨앗)이고 시각은 '실행한 때' 기준 상대값. 접수번호가 같으면 건너뛰어(on conflict) 다시 돌려도 같다.
상권에 이미 가상 신고가 15건 이상이면 그 상권은 건너뛴다(초기화가 먼저 돌았을 때 이중으로 들어가지 않게)."""
from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))
from app.domain.demo import synthetic as s  # noqa: E402

T0 = datetime(2026, 12, 19, 5, 0, tzinfo=UTC)
GEN = 1000  # 초기화(코드 경로)가 쓰는 세대 번호는 보관 건수라 이 값과 겹치지 않는다. 겹쳐도 접수번호 충돌은 on conflict 가 막는다.


def q(v: object) -> str:
    return "null" if v is None else "'" + str(v).replace("'", "''") + "'"


def mins(r: dict, k: str) -> str:
    return "null" if r[k] is None else str(r[k])


def main() -> None:
    rows = s.build_extra_rows(T0, GEN)
    seen: dict[str, int] = {}
    old = dict(zip((a for a, _, _ in s.YJ_AREAS), s.YJ_COUNT_V1, strict=True))
    pref = {p: a for a, p, _ in s.YJ_AREAS}
    for r in s.build_yajang_rows(T0, GEN):
        a = pref[r["zone"].split("-")[0]]
        seen[a] = seen.get(a, 0) + 1
        if seen[a] <= dict((x, n) for x, _, n in s.YJ_AREAS)[a] - old[a]:
            rows.append(r)
    vals = ",\n".join(
        f"  ({q(r['code'])}, {q(r['zone'])}, {int((T0 - r['created']).total_seconds() // 60)}, {q(r['cat'])}, {q(r['urg'])}, {q(r['txt'])}, {r['conf']}, "
        f"{q(r['status'])}, {mins(r, 'ack_min')}, {mins(r, 'act_min')}, {mins(r, 'reply_min')}, {q(r['resolve_code'])})"
        for r in rows
    )
    print(f"""-- 가상 신고 보충 {len(rows)}건(사당역·가로수길·창동 + 달빛야장 1기 6곳). 새 행만 넣는다: 기존 행·실제 민원은 건드리지 않는다. 멱등.
-- 실행은 리드가(운영 DB 쓰기). 이 파일은 scripts/gen_synth_topup_sql.py 가 만든다. 시각은 실행 시각 기준.
-- 상권에 가상 신고(보관 안 된 것)가 15건 이상이면 그 상권은 건너뛴다.
begin;
create temp table _syn (code text, zone text, ago_min int, cat text, urg text, txt text, conf numeric, status text,
  ack_min int, act_min int, reply_min int, resolve_code text) on commit drop;
insert into _syn values
{vals};

insert into app.reports (public_code, zone_id, area_id, lang, text_masked, summary_ko, category, urgency, rule_category, rule_urgency,
  ai_source, ai_model, ai_confidence, ai_attempted_at, status, store_ids, created_at, updated_at, ack_due_at, action_due_at, reply_due_at,
  acked_at, resolved_at, replied_at, escalated_at, resolve_code, is_synthetic)
select x.code, z.id, z.area_id, 'ko', x.txt, x.txt, x.cat::app.category, x.urg::app.urgency, x.cat::app.category, x.urg::app.urgency,
  'ai', 'jev-1.14.0', x.conf, t.c, x.status::app.report_status,
  coalesce((select array_agg(st.id) from app.stores st where st.zone_id = z.id), '{{}}'::uuid[]),
  t.c, coalesce(t.rep, t.esc, t.res, t.ack, t.c), d.ack_due, d.action_due, d.reply_due,
  t.ack, t.res, t.rep, t.esc, x.resolve_code::app.resolve_code, true
  from _syn x
  join app.zones z on z.id = x.zone
  cross join lateral (select now() - make_interval(mins => x.ago_min) as c) b
  cross join lateral (select b.c as c,
      b.c + make_interval(mins => x.ack_min) as ack, b.c + make_interval(mins => x.act_min) as res,
      b.c + make_interval(mins => x.reply_min) as rep,
      case when x.status = 'escalated' then b.c + interval '24 hours' end as esc) t
  cross join lateral app.due_times(t.c, x.urg::app.urgency) d
 where (select count(*) from app.reports e where e.is_synthetic and e.archived_at is null and e.area_id = z.area_id) < 15
on conflict (public_code) do nothing;

insert into app.replies (report_id, lang, approved_text, approved_kind, approved_at)
select r.id, 'ko', '민원을 내 주셔서 고맙습니다. 해당 가게에 안내했고 조치를 마쳤습니다.', 'final', r.replied_at
  from app.reports r join _syn x on x.code = r.public_code
 where r.is_synthetic and r.status = 'replied' and r.archived_at is null
   and not exists (select 1 from app.replies y where y.report_id = r.id);

insert into app.report_events (report_id, type, actor_role, detail, created_at)
select r.id, x.type, x.role, x.detail, x.at
  from app.reports r join _syn s on s.code = r.public_code
  cross join lateral (values
    (1, 'received',      'system',   '{{}}'::jsonb, r.created_at),
    (2, 'assigned',      'system',   jsonb_build_object('stores', cardinality(r.store_ids)), r.created_at + interval '1 second'),
    (3, 'acked',         'merchant', '{{}}'::jsonb, r.acked_at),
    (4, 'resolved',      'merchant', jsonb_build_object('code', r.resolve_code::text), r.resolved_at),
    (5, 'draft_created', 'duty',     '{{}}'::jsonb, r.replied_at - interval '2 minutes'),
    (6, 'replied',       'duty',     jsonb_build_object('kind', 'final'), r.replied_at),
    (7, 'auto_escalated', 'system',  jsonb_build_object('demo_shift_min', 0), r.escalated_at)
  ) as x(ord, type, role, detail, at)
 where r.is_synthetic and r.archived_at is null and x.at is not null
   and not exists (select 1 from app.report_events e where e.report_id = r.id)
 order by r.created_at, r.id, x.ord;
commit;""")


if __name__ == "__main__":
    main()
