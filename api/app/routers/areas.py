"""상권·구역·가게·센서 위치(지도용). 한 문장으로 JSON까지 만든다(문장 수가 곧 지연)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core import db, ratelimit
from app.core.areas import AREA_ORDER, known_visible, known_visible_strict, yajang_on
from app.core.auth import Principal, require_roles
from app.core.http import client_ip
from app.domain.signal.pop import PopInfo

router = APIRouter()
PRIVATE_SHORT = "private, max-age=30"
AREAS_IP_PER_MIN = 120  # 분당 상한(상권 지도 한 번이 큰 집계 한 번이다). 직원은 계정당, 둘러보기(guest)는 IP당
STAFF = require_roles("merchant", "duty", "ops", "gu")

_SQL = """
select a.id, a.name, a.poi_code, a.geom_source,
       /*POP*/
       jsonb_build_object('lat', extensions.st_y(a.center), 'lng', extensions.st_x(a.center)) as center,
       extensions.st_asgeojson(a.geom)::jsonb as geom,
       coalesce((select jsonb_agg(jsonb_build_object(
                   'id', z.id, 'name', z.name, 'geom', extensions.st_asgeojson(z.geom)::jsonb,
                   'residential_adjacency', z.residential_adjacency::text, 'open_restaurants', coalesce(vr.open_restaurants, 0),
                   'is_provisional', z.is_provisional, 'qr_token', case when %(ops)s::boolean then z.qr_token end) order by z.id)
                  from app.zones z left join app.v_zone_restaurants vr on vr.zone_id = z.id where z.area_id = a.id), '[]'::jsonb) as zones,
       coalesce((select jsonb_agg(jsonb_build_object(
                   'id', s.id, 'display_name', s.display_name, 'category', s.category, 'is_synthetic', s.is_synthetic,
                   'zone_id', s.zone_id,
                   'position', jsonb_build_object('lat', extensions.st_y(s.geom), 'lng', extensions.st_x(s.geom))) order by s.id)
                  from app.stores s join app.zones z on z.id = s.zone_id where z.area_id = a.id and s.active), '[]'::jsonb) as stores,
       coalesce((select jsonb_agg(jsonb_build_object(
                   'id', ss.id, 'position', jsonb_build_object('lat', extensions.st_y(ss.geom), 'lng', extensions.st_x(ss.geom)),
                   'excluded', ss.excluded, 'excluded_reason', ss.excluded_reason) order by ss.id)
                  from app.sdot_sensors ss
                 where extensions.st_dwithin(a.geom::extensions.geography, ss.geom::extensions.geography, 300)), '[]'::jsonb) as sensors,
       (select count(*)::int from app.permit_restaurants p where extensions.st_contains(a.geom, p.geom)) as open_restaurants
  from app.areas a
 where a.id = any(%(ids)s)
 order by array_position(%(order)s::text[], a.id)
"""


# 스위치가 꺼져 있으면 pop_* 열을 읽지 않는다(아직 열이 없는 DB에서도 지금과 똑같이 동작). 켜져 있으면 app.areas의 열을 읽는다.
_POP_OFF = "'live'::text as pop_mode, null::text as pop_source_name,"
_POP_ON = (
    "coalesce(a.pop_mode, 'live') as pop_mode,"
    " (select s.name from app.areas s where s.id = a.pop_source_area_id and a.pop_mode = 'borrowed') as pop_source_name,"
)


@router.get("/api/v1/areas")
async def list_areas(request: Request, p: Principal = STAFF) -> JSONResponse:
    # 직원은 계정 단위로 센다. 같은 NAT 의 둘러보기가 IP 한도를 써서 직원을 막지 않게 한다(guest 는 id 를 새로 받아도 한도가 새로 시작하지 않게 IP).
    ratelimit.enforce_mem(request, "areas", AREAS_IP_PER_MIN, 60, ident=f"i:{client_ip(request)}" if p.read_only else f"u:{p.user_id}")
    # 운영만 맡은 상권이 비어도 전체. 그 밖은 비면 아무것도 안 준다(L02: duty/now 와 같은 뜻)
    ids = await known_visible(p.area_ids) if p.role == "ops" else await known_visible_strict(p.area_ids)
    sql = _SQL.replace("/*POP*/", _POP_ON if await yajang_on() else _POP_OFF)
    async with db.tx() as conn:
        cur = await conn.execute(sql, {"ops": p.role == "ops" and not p.read_only, "ids": ids, "order": AREA_ORDER})
        rows = await cur.fetchall()
    for r in rows:
        r["pop_note"] = PopInfo(r["pop_mode"], None, r["pop_source_name"]).note  # live면 null
    return JSONResponse({"areas": rows}, headers={"Cache-Control": PRIVATE_SHORT})
