/// <reference types="kakao.maps.d.ts" />
import { useEffect, useState, type ReactNode } from "react";
import dynamic from "next/dynamic";
import Script from "next/script";
import type { S } from "@/lib/labels";
import { Skeleton } from "@/components/ui";
import { kakaoOriginAllowed } from "@/lib/kakao-origins";

const Zones = dynamic(() => import("./map"), {
  ssr: false,
  loading: () => <Skeleton />,
});
const appKey = process.env.NEXT_PUBLIC_KAKAO_MAP_JS_KEY;
// A demo reset can unmount the panel while Next is still loading the script.
// The SDK, not the panel, owns the guard and the five-second deadline.
let sdk: ReturnType<typeof prepareSdk> | undefined;
export function prepareSdk() {
  // Kakao 4.5.34 tries eval("document.namespaces") for legacy IE support.
  const original = window.eval;
  const guard = (code: string) => {
    if (code !== "document.namespaces") return original(code);
    throw new EvalError("Dynamic code is disabled");
  };
  if (process.env.NODE_ENV === "production") window.eval = guard;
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
    if (window.eval === guard) window.eval = original;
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
export type MapProps = {
  me: S["Me"];
  all?: S["Area"][];
  chooseArea: (id: S["AreaId"]) => void;
  zone: string;
  filter: (id: string) => void;
  rows?: S["ReportCore"][];
  // rows가 서버 전체가 아니라 최근 일부일 때(200건 제한)
  partial?: boolean;
};
export type MapState = "waiting" | "failed" | "ready";
export function canShowMap(me: S["Me"]) {
  return (
    me.features.map &&
    !!appKey &&
    typeof location !== "undefined" &&
    kakaoOriginAllowed(location.origin, process.env.NEXT_PUBLIC_KAKAO_ORIGINS)
  );
}
// Start the SDK after the staff shell paints, in parallel with its data.
export default function MapPanel({
  area,
  nonce,
  enabled,
  children,
  ...props
}: MapProps & { area?: S["Area"]; nonce: string; enabled: boolean; children: ReactNode }) {
  const [state, set] = useState<MapState>("waiting");
  const [loader, setLoader] = useState<typeof sdk>();
  useEffect(() => {
    if (!enabled || state !== "waiting") return;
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
  }, [enabled, state]);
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
      {area || props.all?.length ? (
        <Zones {...props} area={area} state={enabled ? state : "failed"} />
      ) : (
        children
      )}
    </>
  );
}
