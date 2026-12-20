/// <reference types="kakao.maps.d.ts" />
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import type { MapProps, MapState } from "./map-loader";
import { api, result } from "@/lib/api/client";
import { type S, level } from "@/lib/labels";
import { areas, shortZone, zoneNo } from "@/lib/ops-labels";
import { interval, clock } from "@/lib/time";
import { formatNumber } from "@/lib/number";
import { Wait, Button, Drawer, Table, Badge } from "@/components/ui";
import { SignalLight } from "@/components/ui/data-parts";
import { isActive } from "@/lib/reports";
import { placeLabels } from "./pins";
import { estimated, estimatedNote, simplify } from "./outline";
import "./map.css";
const sensorName = (excluded: boolean) =>
  excluded ? "소음 센서 (제외)" : "소음 센서";
const point = ({ lat, lng }: S["LatLng"]) => new kakao.maps.LatLng(lat, lng);
function polygons(g: S["GeoJsonGeometry"]) {
  if (g.type === "Point") return [];
  const polys = (
    g.type === "Polygon" ? [g.coordinates] : g.coordinates
  ) as number[][][][];
  return polys.map((poly) =>
    poly.map((ring) => ring.map(([lng, lat]) => point({ lat, lng }))),
  );
}
function outline(g: S["GeoJsonGeometry"], area: string) {
  if (g.type === "Point") return [];
  if (!estimated.has(area)) return polygons(g);
  const polys = (
    g.type === "Polygon" ? [g.coordinates] : g.coordinates
  ) as number[][][][];
  return polys.map((poly) =>
    poly.map((ring) =>
      simplify(ring).map(([lng, lat]) => point({ lat, lng })),
    ),
  );
}
type ZoneMarker = {
  button: HTMLButtonElement;
  shapes: kakao.maps.Polygon[];
  color?: S["SignalLevel"];
};
// Kakao can detach offscreen pins, so resolve CSS variables on the map itself.
function zoneFill(el: HTMLElement, color?: S["SignalLevel"]) {
  return getComputedStyle(el)
    .getPropertyValue("--" + (color ?? "line"))
    .trim();
}
function pin(
  map: kakao.maps.Map,
  position: kakao.maps.LatLng,
  node: HTMLElement,
) {
  const anchor = document.createElement("span");
  anchor.className = "pin-anchor";
  const clickable = node instanceof HTMLButtonElement;
  if (clickable) {
    const hit = document.createElement("span");
    hit.className = "pin-hit";
    hit.append(node);
    anchor.append(hit);
  } else anchor.append(node);
  return new kakao.maps.CustomOverlay({
    position,
    content: anchor,
    map: clickable ? map : undefined,
    xAnchor: 0,
    yAnchor: 0,
    clickable,
    zIndex: clickable ? 10 : 0,
  });
}

function fitMap(
  map: kakao.maps.Map,
  el: HTMLElement,
  bounds: kakao.maps.LatLngBounds,
  buttons: HTMLButtonElement[],
) {
  const k = kakao.maps;
  const layout = () => placeLabels(el);
  k.event.addListener(map, "idle", layout);
  const resize = new ResizeObserver(() => {
    map.relayout();
    if (!bounds.isEmpty()) map.setBounds(bounds, 12, 12, 28, 12);
    layout();
  });
  resize.observe(el);
  const captions = new ResizeObserver(layout);
  buttons.forEach((button) => captions.observe(button));
  return () => {
    k.event.removeListener(map, "idle", layout);
    resize.disconnect();
    captions.disconnect();
    el.replaceChildren();
  };
}

function publicSignal(area: S["AreaId"], ms: number) {
  return {
    queryKey: ["publicSignal", area],
    queryFn: () =>
      result(api.GET("/api/v1/public/signal", { params: { query: { area } } })),
    refetchInterval: interval(ms),
  } as const;
}

type PanelProps = MapProps & { state: MapState };
export default function Panel(props: PanelProps & { area?: S["Area"] }) {
  return props.area ? (
    <Zones {...props} area={props.area} />
  ) : props.all?.length ? (
    <AllAreas {...props} all={props.all} />
  ) : null;
}

function AllAreas({
  all,
  rows,
  partial,
  me,
  state,
  chooseArea,
}: PanelProps & { all: S["Area"][] }) {
  const signals = useQueries({
    queries: all.map((a) => publicSignal(a.id, me.poll.signal_ms)),
  });
  const [failed, setFailed] = useState(false);
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (state !== "ready" || !host.current) return;
    const el = host.current;
    try {
      const k = kakao.maps;
      const map = new k.Map(el, { center: point(all[0].center), level: 9 });
      const bounds = new k.LatLngBounds();
      const buttons = all.map((a) => {
        const choose = () => chooseArea(a.id);
        bounds.extend(point(a.center));
        for (const path of outline(a.geom, a.id)) {
          path[0].forEach((p) => bounds.extend(p));
          const shape = new k.Polygon({
            map,
            path,
            strokeColor: "#1e2a4a",
            strokeWeight: estimated.has(a.id) ? 1.5 : 1,
            strokeStyle: estimated.has(a.id) ? "shortdash" : "solid",
            strokeOpacity: 0.55,
            fillColor: "#1e2a4a",
            fillOpacity: 0.25,
          });
          k.event.addListener(shape, "click", choose);
        }
        const button = document.createElement("button");
        button.type = "button";
        button.className = "pin";
        button.title = a.name;
        button.setAttribute("aria-label", a.name + " 구역 보기");
        button.textContent = areas[a.id];
        button.onclick = choose;
        pin(map, point(a.center), button);
        return button;
      });
      return fitMap(map, el, bounds, buttons);
    } catch {
      queueMicrotask(() => setFailed(true));
    }
  }, [all, state, chooseArea]);
  return (
    <>
      <div className="row between">
        <h2>상권별 현황</h2>
        <small>상권을 누르면 구역이 나옵니다</small>
      </div>
      {state === "failed" || failed ? (
        <small>지도 대신 상권 목록을 보여 드립니다.</small>
      ) : (
        <div
          ref={host}
          className="map city-map"
          aria-label="전체 상권 지도"
          role="region"
        />
      )}
      <div className="area-summary">
        <Table
          head={[
            { label: "상권", width: "31%" },
            { label: partial ? "처리할 민원(최근)" : "처리할 민원", align: "end" },
            "신호",
            { label: "주변 음식점\u200b(공공자료)", align: "end" },
          ]}
          rows={all.map((a, i) => {
            const count = rows?.filter(
              (r) => r.area_id === a.id && isActive(r.status),
            ).length;
            const signal = signals[i];
            return [
              <Button
                key={a.id}
                title={a.name}
                onClick={() => chooseArea(a.id)}
              >
                {areas[a.id]}
              </Button>,
              count == null ? "—" : `${formatNumber(count)}건`,
              signal.data?.pop_mode === "pattern" ? (
                <small key="signal">평소 패턴 · 실시간 아님</small>
              ) : signal.data ? (
                <SignalLight key="signal" small value={signal.data.level_now} />
              ) : signal.error ? (
                "확인 필요"
              ) : (
                "확인 중"
              ),
              `${formatNumber(a.open_restaurants)}곳`,
            ];
          })}
        />
      </div>
    </>
  );
}

function Zones({
  area: a,
  me,
  rows,
  partial,
  zone,
  filter,
  state: sdkState,
}: MapProps & { area: S["Area"]; state: MapState }) {
  const [listing, show] = useState(false);
  const [shops, setShops] = useState(false);
  const [sensors, setSensors] = useState(false);
  const [failed, setFailed] = useState(false);
  const state = failed ? "failed" : sdkState;
  const host = useRef<HTMLDivElement>(null);
  const markers = useRef(new Map<string, ZoneMarker>());
  const query = { area: a.id };
  const guess = estimated.has(a.id);
  const signal = useQuery(publicSignal(a.id, me.poll.signal_ms));
  const board = useQuery({
    queryKey: ["live", a.id],
    queryFn: () =>
      result(
        api.GET("/api/v1/signals", {
          params: { query: { ...query, run: "live" } },
        }),
      ),
    refetchInterval: interval(me.poll.signal_ms),
  });
  const hour = Number(
    clock(board.data?.computed_at ?? me.server_time).slice(0, 2),
  );
  // 평소 패턴 상권(상봉)은 실시간 신호가 아니므로 색을 내지 않는다.
  const pattern = (signal.data?.pop_mode ?? a.pop_mode) === "pattern";
  const zones = a.zones.map((z) => {
    const cell = board.data?.cells.find(
      (c) => c.zone_id === z.id && c.hour === hour,
    );
    return {
      ...z,
      count: rows?.filter((r) => r.zone_id === z.id && isActive(r.status))
        .length,
      cell,
      color: pattern ? undefined : (cell?.level ?? signal.data?.level_now),
    };
  });
  const layers = useRef<((shops: boolean, sensors: boolean) => void) | null>(
    null,
  );
  const initialZones = useEffectEvent(() => zones);

  useEffect(() => {
    if (state !== "ready" || !host.current) return;
    const el = host.current;
    const pins = markers.current;
    try {
      const k = kakao.maps;
      const map = new k.Map(el, { center: point(a.center), level: 4 });
      const bounds = new k.LatLngBounds();
      const boundary = outline(a.geom, a.id);
      const guess = estimated.has(a.id);
      if (boundary.length) {
        const { lat, lng } = a.center;
        const outer = [
          [-1, -1],
          [-1, 1],
          [1, 1],
          [1, -1],
        ].map(([y, x]) => new k.LatLng(lat + y, lng + x));
        new k.Polygon({
          map,
          path: [outer, ...boundary.flat()],
          strokeWeight: 0,
          strokeOpacity: 0,
          fillColor: "#fff",
          fillOpacity: 0.55,
        });
      }
      for (const path of boundary) {
        new k.Polygon({
          path,
          map,
          strokeWeight: guess ? 2 : 1,
          strokeStyle: guess ? "shortdash" : "solid",
          strokeOpacity: guess ? 0.8 : 0.45,
          strokeColor: "#1e2a4a",
          fillOpacity: 0,
          zIndex: 1,
        });
        path[0].forEach((p) => bounds.extend(p));
      }
      initialZones().forEach((z) => {
        const fillColor = zoneFill(el, z.color);
        const shapes: kakao.maps.Polygon[] = [];
        const box = new k.LatLngBounds();
        const choose = () => filter(z.id);
        for (const path of polygons(z.geom)) {
          path[0].forEach((p) => {
            box.extend(p);
            bounds.extend(p);
          });
          const poly = new k.Polygon({
            path,
            map,
            strokeWeight: 1,
            strokeOpacity: 0.32,
            strokeColor: "#1e2a4a",
            fillColor,
            fillOpacity: 0.35,
            zIndex: 1,
          });
          shapes.push(poly);
          k.event.addListener(poly, "click", choose);
        }
        if (box.isEmpty()) return;
        const lo = box.getSouthWest(),
          hi = box.getNorthEast();
        const button = document.createElement("button");
        button.onclick = choose;
        pins.set(z.id, { button, shapes, color: z.color });
        pin(
          map,
          new k.LatLng(
            (lo.getLat() + hi.getLat()) / 2,
            (lo.getLng() + hi.getLng()) / 2,
          ),
          button,
        );
      });
      function dot(position: S["LatLng"], title: string, style: string) {
        const node = document.createElement("span");
        node.className = "pin map-dot " + style;
        node.title = title;
        node.setAttribute("aria-hidden", "true");
        return pin(map, point(position), node);
      }
      const stores = a.stores.map((s) =>
        dot(s.position, s.display_name + " (가상 상호)", "shop"),
      );
      const devices = a.sensors.map((s) =>
        dot(
          s.position,
          sensorName(s.excluded),
          s.excluded ? "sensor excluded" : "sensor",
        ),
      );
      layers.current = (shops, sensors) => {
        stores.forEach((p) => p.setMap(shops ? map : null));
        devices.forEach((p) => p.setMap(sensors ? map : null));
        placeLabels(el);
      };
      const dispose = fitMap(
        map,
        el,
        bounds,
        Array.from(pins.values(), (p) => p.button),
      );
      return () => {
        dispose();
        layers.current = null;
        pins.clear();
      };
    } catch {
      pins.clear();
      queueMicrotask(() => setFailed(true));
    }
  }, [state, a, filter]);
  useEffect(() => {
    layers.current?.(shops, sensors);
  }, [shops, sensors, state, a, filter]);
  // Polling must not reset the operator's zoom, pan or keyboard focus.
  useEffect(() => {
    if (!host.current) return;
    for (const z of zones) {
      const marker = markers.current.get(z.id);
      if (!marker) continue;
      const { button, shapes } = marker;
      const { color } = z;
      if (marker.color !== color) {
        const fillColor = zoneFill(host.current, color);
        shapes.forEach((shape) => shape.setOptions({ fillColor }));
        marker.color = color;
      }
      const light = color ? level[color] : "";
      const count = z.count == null ? "확인 중" : `${formatNumber(z.count)}건`;
      const label = `${shortZone(z.name)} ${light} 처리할 민원 ${count}`;
      const selected = zone === z.id;
      const dim = !!zone && !selected;
      if (
        button.getAttribute("aria-pressed") !== String(selected) ||
        button.hasAttribute("data-dim") !== dim
      ) {
        button.setAttribute("aria-pressed", String(selected));
        button.toggleAttribute("data-dim", dim);
        shapes.forEach((shape) =>
          shape.setOptions({
            strokeWeight: selected ? 2 : 1,
            strokeOpacity: selected ? 0.85 : dim ? 0.16 : 0.32,
            zIndex: selected ? 2 : 1,
            fillOpacity: selected ? 0.55 : dim ? 0.18 : 0.35,
          }),
        );
      }
      if (button.title === label) continue;
      button.title = label;
      button.setAttribute("aria-label", label);
      const number =
        z.name.match(/(\d+)구역/)?.[1] ?? String(zones.indexOf(z) + 1);
      button.replaceChildren(`${number}구역`);
      if (z.count) {
        const badge = document.createElement("b");
        badge.textContent = formatNumber(z.count);
        button.append(badge);
      }
      button.className = "pin " + (color ?? "");
    }
  });
  return (
    <>
      <div className="row between">
        <h2>구역별 현황</h2>
        <div className="row area-state">
          지금 상권 민원 위험도
          {pattern ? (
            <small>평소 패턴 · 실시간 아님</small>
          ) : signal.data ? (
            <SignalLight small value={signal.data.level_now} />
          ) : (
            <small>{signal.error ? "확인 필요" : "확인 중"}</small>
          )}
          {(guess || zones.some((z) => z.is_provisional)) && (
            <details className="help">
              <summary aria-label="구역 경계 안내">ⓘ</summary>
              {guess && (
                <p>
                  점선은 {estimatedNote}입니다. 골목 도로명 영업 중
                  일반음식점 점마다 20m 둘레를 합쳐 만들어, 점 모양을 따라
                  물렁한 윤곽이 됩니다.
                </p>
              )}
              {zones.some((z) => z.is_provisional) && (
                <p>구역 경계는 현장 확인 전 임시 경계입니다.</p>
              )}
            </details>
          )}
        </div>
      </div>
      {state !== "failed" && (
        <>
          <div
            ref={host}
            className="map"
            aria-label="구역 지도"
            role="region"
          />
          <div className="map-key">
            <div className="swatches">
              {(["green", "yellow", "red"] as const).map((k) => (
                <span key={k}>
                  <i aria-hidden="true" style={{ background: `var(--${k})` }} />
                  {level[k]}
                </span>
              ))}
              <span>
                <b aria-hidden="true" />처리할 민원
              </span>
              {guess && (
                <span>
                  <u aria-hidden="true" className="dash-key" />
                  {estimatedNote}
                </span>
              )}
            </div>
            <div className="row">
              <label>
                <input
                  type="checkbox"
                  checked={shops}
                  onChange={(e) => setShops(e.target.checked)}
                />
                <i aria-hidden="true" className="map-dot shop" /> 가게
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={sensors}
                  onChange={(e) => setSensors(e.target.checked)}
                />
                <i aria-hidden="true" className="map-dot sensor" /> 소음 센서
              </label>
            </div>
          </div>
        </>
      )}
      {state === "failed" && (
        <small>지도 대신 구역 목록을 보여 드립니다.</small>
      )}
      {rows && rows.length > 0 && !rows.some((r) => isActive(r.status)) && (
        <small className="map-note">
          지금 처리할 민원은 0건이에요{partial ? " (최근 민원 기준)" : ""}. 이 상권
          민원 {formatNumber(rows.length)}건은 모두 회신했거나 지자체로 넘겼어요.
        </small>
      )}
      <div className="zones">
        <div className="zone-head" aria-hidden="true">
          <span>구역</span>
          <span>처리할 민원</span>
          <span>주변 음식점(공공자료)</span>
        </div>
        {zones.map((z) => (
          <div className="zone-hit" key={z.id}>
            <Button
              className="record zone"
              aria-description={`${shortZone(z.name)} ${z.color ? level[z.color] : ""} 처리할 민원 ${z.count == null ? "확인 중" : formatNumber(z.count) + "건"} 주변 음식점 ${formatNumber(z.open_restaurants)}곳`}
              aria-pressed={zone === z.id}
              onClick={() => filter(zone === z.id ? "" : z.id)}
            >
              <strong>
                {z.color && (
                  <span
                    className={"light " + z.color}
                    aria-hidden="true"
                  />
                )}
                {zoneNo(z.name)}
              </strong>
              <span>{z.count == null ? "—" : `${formatNumber(z.count)}건`}</span>
              <span>{formatNumber(z.open_restaurants)}곳</span>
            </Button>
          </div>
        ))}
      </div>
      {board.error && <Wait q={board} />}
      <Button onClick={() => show(true)}>가게·센서 목록</Button>
      {listing && (
        <Drawer title="가게·센서 목록" close={() => show(false)}>
          <h3 className="row between store-heading">
            가게 <small>가상 상호</small>
          </h3>
          {a.stores.length ? (
            <Table
              head={[
                { label: "구역", width: "22%" },
                { label: "가게", align: "start", width: "50%" },
                "업태",
              ]}
              rows={a.zones.flatMap((z) =>
                a.stores
                  .filter((s) => s.zone_id === z.id)
                  .map((s) => [
                    zoneNo(z.name),
                    s.display_name,
                    s.category,
                  ]),
              )}
            />
          ) : (
            <small>가게 자료가 없습니다</small>
          )}
          <h3>소음 센서</h3>
          <Table
            head={["센서 번호", "상태"]}
            rows={a.sensors.map((s) => [
              s.id,
              <Badge key={s.id} tone={s.excluded ? "" : "green"}>
                {s.excluded ? "제외" : "사용 가능"}
              </Badge>,
            ])}
          />
        </Drawer>
      )}
    </>
  );
}
