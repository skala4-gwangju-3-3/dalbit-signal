/// <reference types="kakao.maps.d.ts" />
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { MapProps, MapState } from "./map-loader";
import { api, result } from "@/lib/api/client";
import { type S, level } from "@/lib/labels";
import { interval, clock } from "@/lib/time";
import { formatNumber } from "@/lib/number";
import {
  SignalLight,
  Wait,
  Button,
  Drawer,
  Table,
  Badge,
} from "@/components/ui";
import { placeLabels } from "./pins";
const sensorName = (excluded: boolean) =>
  excluded ? "소음 센서 · 제외" : "소음 센서";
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
export default function Zones({
  area: a,
  me,
  rows,
  zone,
  filter,
  state: sdkState,
}: MapProps & { area: S["Area"]; state: MapState }) {
  const [listing, show] = useState(false);
  const [failed, setFailed] = useState(false);
  const state = failed ? "failed" : sdkState;
  const host = useRef<HTMLDivElement>(null);
  const markers = useRef(new Map<string, ZoneMarker>());
  const query = { area: a.id };
  const signal = useQuery({
    queryKey: ["publicSignal", a.id],
    queryFn: () =>
      result(api.GET("/api/v1/public/signal", { params: { query } })),
    refetchInterval: interval(me.poll.signal_ms),
  });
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
  const zones = a.zones.map((z) => {
    const cell = board.data?.cells.find(
      (c) => c.zone_id === z.id && c.hour === hour,
    );
    return {
      ...z,
      count: rows.filter(
        (r) =>
          r.zone_id === z.id &&
          !["replied", "hidden", "escalated"].includes(r.status),
      ).length,
      cell,
      color: cell?.level ?? signal.data?.level_now,
    };
  });
  const initialZones = useEffectEvent(() => zones);

  useEffect(() => {
    if (state !== "ready" || !host.current) return;
    const el = host.current;
    const pins = markers.current;
    try {
      const k = kakao.maps;
      const map = new k.Map(el, { center: point(a.center), level: 4 });
      const bounds = new k.LatLngBounds();
      for (const path of polygons(a.geom)) {
        new k.Polygon({
          path,
          map,
          strokeWeight: 3,
          strokeColor: "#1e2a4a",
          fillOpacity: 0,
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
            strokeColor: "#1e2a4a",
            fillColor,
            fillOpacity: 0.35,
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
          new k.LatLng(
            (lo.getLat() + hi.getLat()) / 2,
            (lo.getLng() + hi.getLng()) / 2,
          ),
          button,
        );
      });
      function pin(position: kakao.maps.LatLng, node: HTMLElement) {
        const anchor = document.createElement("span");
        anchor.className = "pin-anchor";
        const clickable = node instanceof HTMLButtonElement;
        if (clickable) {
          const hit = document.createElement("span");
          hit.className = "pin-hit";
          hit.append(node);
          anchor.append(hit);
        } else anchor.append(node);
        new k.CustomOverlay({
          position,
          content: anchor,
          map,
          xAnchor: 0,
          yAnchor: 0,
          clickable,
          zIndex: clickable ? 1 : 0,
        });
      }
      function dot(position: S["LatLng"], title: string, style: string) {
        const node = document.createElement("span");
        node.className = "pin map-dot " + style;
        node.title = title;
        node.setAttribute("aria-hidden", "true");
        pin(point(position), node);
      }
      a.stores.forEach((s) =>
        dot(s.position, s.display_name + " (가상 상호)", "shop"),
      );
      a.sensors.forEach((s) =>
        dot(
          s.position,
          sensorName(s.excluded),
          s.excluded ? "sensor excluded" : "sensor",
        ),
      );
      const layout = () => {
        el.dataset.zoom = map.getLevel() <= 3 ? "near" : "wide";
        placeLabels(el);
      };
      k.event.addListener(map, "idle", layout);
      const resize = new ResizeObserver(() => {
        map.relayout();
        if (!bounds.isEmpty()) map.setBounds(bounds, 12, 12, 28, 12);
        layout();
      });
      resize.observe(el);
      const captions = new ResizeObserver(layout);
      pins.forEach(({ button }) => captions.observe(button));
      return () => {
        k.event.removeListener(map, "idle", layout);
        resize.disconnect();
        captions.disconnect();
        pins.clear();
        el.replaceChildren();
      };
    } catch {
      pins.clear();
      queueMicrotask(() => setFailed(true));
    }
  }, [state, a, filter]);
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
      const count = `${formatNumber(z.count)}건`;
      const label = `${z.name} ${light} 열린 신고 ${count}`;
      const pressed = String(zone === z.id);
      if (button.getAttribute("aria-pressed") !== pressed) {
        button.setAttribute("aria-pressed", pressed);
        shapes.forEach((shape) =>
          shape.setOptions({
            strokeWeight: zone === z.id ? 4 : 1,
            fillOpacity: zone === z.id ? 0.6 : 0.35,
          }),
        );
      }
      if (button.title === label) continue;
      button.title = label;
      button.setAttribute("aria-label", label);
      const number =
        z.name.match(/(\d+)구역/)?.[1] ?? String(zones.indexOf(z) + 1);
      const unit = document.createElement("span");
      unit.textContent = "구역";
      const dot = document.createElement("i");
      button.replaceChildren(number, unit, dot, count);
      button.className = "pin " + (color ?? "");
    }
  });
  return (
    <>
      <div className="row between">
        <h2>구역별 현황</h2>
        <div className="row area-state">
          지금 상권 신호
          {signal.data ? (
            <SignalLight small value={signal.data.level_now} />
          ) : (
            <small>{signal.error ? "확인 필요" : "확인 중"}</small>
          )}
          {zones.some((z) => z.is_provisional) && (
            <details className="help">
              <summary aria-label="구역 경계 안내">ⓘ</summary>
              <p>구역 경계는 현장 확인 전 임시 경계입니다.</p>
            </details>
          )}
        </div>
      </div>
      {state !== "failed" && (
        <div ref={host} className="map" aria-label="구역 지도" role="region" />
      )}
      {state === "failed" && (
        <small>지도 대신 구역 목록을 보여 드립니다.</small>
      )}
      <div className="zones">
        {zones.map((z) => (
          <div className="zone-hit" key={z.id}>
            <Button
              className="record zone"
              aria-pressed={zone === z.id}
              onClick={() => filter(zone === z.id ? "" : z.id)}
            >
              <strong>
                {z.color && (
                  <span
                    className={"light " + z.color}
                    aria-label={level[z.color]}
                    role="img"
                  />
                )}
                {z.name.match(/\d+구역$/)?.[0] ?? z.name}
              </strong>
              <span>
                열린 신고 <b>{formatNumber(z.count)}건</b>
              </span>
              <span>
                음식점 <b>{formatNumber(z.open_restaurants)}곳</b>
              </span>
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
            <div className="table-scroll stores">
              <table>
                <thead>
                  <tr>
                    <th scope="col">구역</th>
                    <th scope="col">가게</th>
                    <th scope="col">업태</th>
                  </tr>
                </thead>
                {a.zones.map((z) => {
                  const stores = a.stores.filter((s) => s.zone_id === z.id);
                  return stores.length ? (
                    <tbody key={z.id}>
                      {stores.map((s, i) => (
                        <tr key={s.id}>
                          {i === 0 && (
                            <th scope="rowgroup" rowSpan={stores.length}>
                              {z.name.match(/\d+구역$/)?.[0] ?? z.name}
                            </th>
                          )}
                          <td>{s.display_name}</td>
                          <td>{s.category}</td>
                        </tr>
                      ))}
                    </tbody>
                  ) : null;
                })}
              </table>
            </div>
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
