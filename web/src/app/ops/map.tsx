/// <reference types="kakao.maps.d.ts" />
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Script from "next/script";
import { api, result } from "@/lib/api/client";
import { type S, level } from "@/lib/labels";
import { interval, clock } from "@/lib/time";
import { SignalLight, Wait, Button } from "@/components/ui";
import { placeLabels } from "./pins";
const appKey = process.env.NEXT_PUBLIC_KAKAO_MAP_JS_KEY;
// A demo reset can unmount the panel while Next is still loading the script.
// The SDK, not the panel, owns the guard and the five-second deadline.
let sdk: ReturnType<typeof prepareSdk> | undefined;
function prepareSdk() {
  // Kakao 4.5.34 tries eval("document.namespaces") for legacy IE support.
  const original = window.eval;
  const denyEval = () => {
    throw new EvalError("Dynamic code is disabled");
  };
  if (process.env.NODE_ENV === "production") window.eval = denyEval;
  let phase: "script" | "maps" | "done" = "script";
  let resolve!: (state: "ready" | "failed") => void;
  const result = new Promise<"ready" | "failed">((done) => {
    resolve = done;
  });
  const timer = setTimeout(onError, 5000);
  function finish(state: "ready" | "failed") {
    if (phase === "done") return;
    phase = "done";
    clearTimeout(timer);
    if (window.eval === denyEval) window.eval = original;
    resolve(state);
  }
  function onError() {
    finish("failed");
  }
  function onLoad() {
    if (phase !== "script") return;
    phase = "maps";
    try {
      kakao.maps.load(() => finish("ready"));
    } catch {
      onError();
    }
  }
  return { result, onLoad, onError };
}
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
type Props = {
  me: S["Me"];
  area: S["Area"];
  zone: string;
  filter: (id: string) => void;
  rows: S["ReportCore"][];
  nonce: string;
};
export default function MapPanel({
  area: a,
  me,
  rows,
  zone,
  filter,
  nonce,
}: Props) {
  const enabled =
    me.features.map &&
    appKey &&
    ["http://localhost:3000", "https://dalbit-signal.vercel.app"].includes(
      location.origin,
    );
  const [state, set] = useState<"waiting" | "failed" | "ready">(
    enabled ? "waiting" : "failed",
  );
  const [loader, setLoader] = useState<typeof sdk>();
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
      title: z.name + (z.is_provisional ? " (임시)" : ""),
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
    if (state !== "waiting") return;
    let active = true;
    queueMicrotask(() => {
      if (!active) return;
      const load = (sdk ??= prepareSdk());
      setLoader(load);
      load.result.then((status) => {
        if (active) set(status);
      });
    });
    return () => {
      active = false;
    };
  }, [state]);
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
        anchor.append(node);
        const clickable = node instanceof HTMLButtonElement;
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
      const layout = () => placeLabels(el);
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
      queueMicrotask(() => set("failed"));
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
      const name = z.title.startsWith(a.name + " ")
        ? z.title.slice(a.name.length + 1)
        : z.title;
      const text = `${name}\n${light} ${z.count}건`;
      if (button.textContent === text) continue;
      button.textContent = text;
      button.setAttribute(
        "aria-label",
        `${z.title} ${light} 열린 신고 ${z.count}건`,
      );
      button.className = "pin " + (color ?? "");
    }
  });
  return (
    <>
      {enabled && loader && state === "waiting" && (
        <Script
          nonce={nonce}
          strategy="afterInteractive"
          src={`https://dapi.kakao.com/v2/maps/sdk.js?appkey=${appKey}&autoload=false`}
          onLoad={loader.onLoad}
          onError={loader.onError}
        />
      )}
      <div className="row between">
        <span>지금 상권 신호</span>
        {signal.data ? (
          <SignalLight value={signal.data.level_now} />
        ) : (
          <Wait q={signal} />
        )}
      </div>
      {state !== "failed" && (
        <div ref={host} className="map" aria-label="구역 지도" role="region" />
      )}
      {state === "failed" && (
        <small>지도 대신 구역 목록을 보여 드립니다.</small>
      )}
      {zones.map((z) => (
        <Button
          key={z.id}
          className="record zone"
          aria-pressed={zone === z.id}
          onClick={() => filter(zone === z.id ? "" : z.id)}
        >
          <strong>{z.title}</strong>
          <span className="row between">
            {z.cell ? (
              <SignalLight value={z.cell.level} score={z.cell.score} />
            ) : signal.data ? (
              <SignalLight value={signal.data.level_now} />
            ) : null}
            <small>
              열린 신고 {z.count}건 · 영업 중 음식점 {z.open_restaurants}곳
            </small>
          </span>
        </Button>
      ))}
      {board.error && <Wait q={board} />}
      <details>
        <summary>가게·센서 목록</summary>
        {a.stores.map((s) => (
          <p key={s.id}>
            <span className="map-dot shop" aria-hidden="true" />{" "}
            {s.display_name} · 가상 상호 · {s.category}
          </p>
        ))}
        {a.sensors.map((s) => (
          <p key={s.id}>
            <span
              className={
                s.excluded ? "map-dot sensor excluded" : "map-dot sensor"
              }
              aria-hidden="true"
            />{" "}
            {sensorName(s.excluded)} <small>({s.id})</small>
          </p>
        ))}
      </details>
    </>
  );
}
