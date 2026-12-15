/// <reference types="kakao.maps.d.ts" />
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Script from "next/script";
import { api, result } from "@/lib/api/client";
import { type S } from "@/lib/labels";
import { interval, clock } from "@/lib/time";
import { SignalLight, Wait, Button } from "@/components/ui";
const appKey = process.env.NEXT_PUBLIC_KAKAO_MAP_JS_KEY;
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
  const host = useRef<HTMLDivElement>(null);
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
  const zones = a.zones.map((z) => ({
    ...z,
    title: z.name + (z.is_provisional ? " (임시)" : ""),
    count: rows.filter(
      (r) =>
        r.zone_id === z.id &&
        !["replied", "hidden", "escalated"].includes(r.status),
    ).length,
    cell: board.data?.cells.find((c) => c.zone_id === z.id && c.hour === hour),
  }));
  const overlay = JSON.stringify(
    zones.map((z) => [z.count, z.cell?.level ?? signal.data?.level_now]),
  );
  useEffect(() => {
    if (state !== "waiting") return;
    const timer = setTimeout(() => set("failed"), 5000);
    return () => clearTimeout(timer);
  }, [state]);
  useEffect(() => {
    if (state !== "ready" || !host.current) return;
    const el = host.current;
    const data = JSON.parse(overlay) as [number, S["SignalLevel"] | null][];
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
      if (!bounds.isEmpty()) map.setBounds(bounds);
      function label(
        position: kakao.maps.LatLng,
        text: string,
        style: string,
        click?: () => void,
      ) {
        const node = document.createElement(click ? "button" : "span");
        node.textContent = text;
        node.className = "pin " + style;
        if (click) node.onclick = click;
        new k.CustomOverlay({
          position,
          content: node,
          map,
          clickable: !!click,
        });
      }
      a.zones.forEach((z, i) => {
        const [n, color] = data[i];
        for (const path of polygons(z.geom)) {
          const box = new k.LatLngBounds();
          path[0].forEach((p) => box.extend(p));
          const choose = () => filter(z.id);
          const poly = new k.Polygon({
            path,
            map,
            strokeWeight: 1,
            strokeColor: "#1e2a4a",
            fillOpacity: 0.35,
            fillColor: color
              ? getComputedStyle(el)
                  .getPropertyValue("--" + color)
                  .trim()
              : "#e3e6eb",
          });
          k.event.addListener(poly, "click", choose);
          const lo = box.getSouthWest(),
            hi = box.getNorthEast();
          label(
            new k.LatLng(
              (lo.getLat() + hi.getLat()) / 2,
              (lo.getLng() + hi.getLng()) / 2,
            ),
            `${z.name}${z.is_provisional ? " (임시)" : ""} · ${n}건`,
            color ?? "",
            choose,
          );
        }
      });
      a.stores.forEach((s) =>
        label(point(s.position), s.display_name + " (가상 상호)", "shop"),
      );
      a.sensors.forEach((s) =>
        label(
          point(s.position),
          s.id + (s.excluded ? " 제외" : ""),
          s.excluded ? "sensor excluded" : "sensor",
        ),
      );
      const resize = new ResizeObserver(() => map.relayout());
      resize.observe(el);
      return () => {
        resize.disconnect();
        el.replaceChildren();
      };
    } catch {
      queueMicrotask(() => set("failed"));
    }
  }, [state, a, filter, overlay]);
  return (
    <>
      {enabled && state !== "failed" && (
        <Script
          nonce={nonce}
          strategy="afterInteractive"
          src={`https://dapi.kakao.com/v2/maps/sdk.js?appkey=${appKey}&autoload=false`}
          onReady={() => {
            try {
              kakao.maps.load(() =>
                set((s) => (s === "waiting" ? "ready" : s)),
              );
            } catch {
              set("failed");
            }
          }}
          onError={() => set("failed")}
        />
      )}
      {signal.data ? (
        <div className="row between">
          <span>지금 상권 신호</span>
          <SignalLight value={signal.data.level_now} />
        </div>
      ) : (
        <Wait q={signal} />
      )}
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
            {s.display_name} · 가상 상호 · {s.category}
          </p>
        ))}
        {a.sensors.map((s) => (
          <p key={s.id}>
            {s.id} {s.excluded ? "제외" : "사용"}
          </p>
        ))}
      </details>
    </>
  );
}
