"""상권·구역·가게·센서 위치(지도용). 한 문장으로 JSON까지 만든다(문장 수가 곧 지연)."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core import db
from app.core.areas import AREA_ORDER, known
from app.core.auth import Principal, require_roles

router = APIRouter()
PRIVATE_SHORT = "private, max-age=30"
STAFF = require_roles("merchant", "duty", "ops", "gu")

_SQL = """
select a.id, a.name, a.poi_code, a.geom_source,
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


@router.get("/api/v1/areas")
async def list_areas(p: Principal = STAFF) -> JSONResponse:
    ids = known(p.area_ids)
    async with db.tx() as conn:
        cur = await conn.execute(_SQL, {"ops": p.role == "ops" and not p.read_only, "ids": ids, "order": AREA_ORDER})
        rows = await cur.fetchall()
    return JSONResponse({"areas": rows}, headers={"Cache-Control": PRIVATE_SHORT})
