"use client";
import { useQuery } from "@tanstack/react-query";
import { MetaList } from "@/components/meta-list";
import { useCallback, useEffect, useState, useRef } from "react";
import { getAreas } from "@/lib/api/client";
import { keys } from "@/lib/labels";
import { areaGroups, areaOptions } from "@/lib/ops-labels";
import { Select } from "@/components/ui/select";
import { Staff } from "@/components/staff";
import {
  Badge,
  Button,
  Wait,
  Wordmark,
  EmptyState,
  ErrorState,
  Dialog,
} from "@/components/ui";
export default function Page() {
  return (
    <Staff allow={["ops"]} guestPreview={<Preview />}>
      {() => <Print />}
    </Staff>
  );
}
function Preview() {
  return (
    <main className="wrap stack qr-preview">
      <h1>QR 인쇄</h1>
      <p>구역마다 붙이는 신고용 QR을 인쇄하는 화면이에요.</p>
      <figure className="poster card">
        <Wordmark />
        <figcaption>신고 안내판 예시</figcaption>
        <svg
          role="img"
          aria-label="신고용 QR 예시"
          width="168"
          height="168"
          viewBox="0 0 25 25"
          fill="currentColor"
        >
          <path
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            d="M3 3h5v5H3zM17 3h5v5h-5zM3 17h5v5H3z"
          />
          <path d="M5 5h1v1H5zM19 5h1v1h-1zM5 19h1v1H5zM11 2h3v3h-1v2h-2zM11 9h2v2h3v2h-5zM2 11h3v2H2zM7 11h2v3H7zM18 11h5v2h-3v2h-2zM11 15h2v4h-2zM15 15h2v3h3v2h-5zM21 16h2v3h-2zM11 21h3v2h-3zM17 21h2v2h-2zM21 21h2v2h-2z" />
        </svg>
        <p>위급하면 112·119로 먼저 신고하세요.</p>
      </figure>
    </main>
  );
}
type Zone = { name: string; qr_token?: string | null };
type Verify = { verified?: (url: string) => void };
function Code({ zone, verified }: { zone: Zone } & Verify) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [needsCheck, warn] = useState(false);
  const prefix = location.origin + "/r/";
  const url = prefix + zone.qr_token;
  const [error, fail] = useState<unknown>();
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const canvas = ref.current!;
    let live = true;
    async function generate() {
      const qr = await import("qrcode");
      if (!live) return;
      await qr.toCanvas(canvas, url, {
        errorCorrectionLevel: "H",
        width: 900,
        margin: 4,
      });
      canvas.style.removeProperty("width");
      canvas.style.removeProperty("height");
      const detector = (
        window as Window & {
          BarcodeDetector?: new (opts: { formats: string[] }) => {
            detect: (el: HTMLCanvasElement) => Promise<{ rawValue: string }[]>;
          };
        }
      ).BarcodeDetector;
      if (!detector) return warn(true);
      try {
        const hits = await new detector({ formats: ["qr_code"] }).detect(
          canvas,
        );
        if (!live) return;
        if (hits.some((h) => h.rawValue === url)) verified?.(url);
        else warn(true);
      } catch {
        if (live) warn(true);
      }
    }
    void generate().catch(fail);
    return () => {
      live = false;
    };
  }, [url, attempt, verified]);
  return (
    <section className="poster">
      <Wordmark />
      <h2>{zone.name}</h2>
      <p>휴대폰 카메라로 찍어 불편을 알려 주세요.</p>
      <canvas ref={ref} aria-label={zone.name + " 신고 QR"} />
      <p>이름과 전화번호는 쓰지 않아도 됩니다.</p>
      <a href={url}>
        {prefix}
        <wbr />
        {zone.qr_token}
      </a>
      <p>위급하면 112·119로 먼저 신고하세요.</p>
      {(needsCheck || error != null) && (
        <small className="noPrint">
          <Badge tone="warning">주소 확인 필요</Badge>
        </small>
      )}
      {error != null && (
        <ErrorState
          error={error}
          retry={() => {
            fail(null);
            retry(attempt + 1);
          }}
        />
      )}
    </section>
  );
}
type Sheet = { id: string; name: string; zones: Zone[]; desk: boolean };
function Posters({ sheet, verified }: { sheet: Sheet } & Verify) {
  return (
    <div className={sheet.desk ? "sheet desk" : "sheet"}>
      {sheet.zones.map((z) => (
        <Code key={z.qr_token} zone={z} verified={verified} />
      ))}
    </div>
  );
}
function Print() {
  const q = useQuery({ queryKey: ["areas"], queryFn: getAreas });
  const [area, setArea] = useState<keyof typeof areaOptions>(() => {
    const requested = new URLSearchParams(location.search).get("area");
    return keys(areaOptions).find((id) => id === requested) ?? "all";
  });
  const [selected, select] = useState<string>();
  const [checked, update] = useState<Set<string>>(() => new Set());
  const verified = useCallback(
    (url: string) =>
      update((prev) => (prev.has(url) ? prev : new Set(prev).add(url))),
    [],
  );
  const available =
    q.data?.areas
      .map((a) => ({ ...a, zones: a.zones.filter((z) => z.qr_token) }))
      .filter((a) => a.zones.length) ?? [];
  const areas = available.filter((a) => area === "all" || a.id === area);
  const zones = areas.flatMap((a) => a.zones);
  const count = zones.filter((z) =>
    checked.has(location.origin + "/r/" + z.qr_token),
  ).length;
  const groups = areas.map((a) => ({
    name: a.name,
    sheets: a.zones.map((z) => ({
      id: z.id,
      name: z.name,
      zones: [z],
      desk: false,
    })),
  }));
  const desks = areas.flatMap((a) =>
    Array.from({ length: Math.ceil(a.zones.length / 4) }, (_, i) => ({
      id: `desk-${a.id}-${i}`,
      name: `${a.name} 탁상용 ${i + 1}`,
      zones: a.zones.slice(i * 4, i * 4 + 4),
      desk: true,
    })),
  );
  const sections = [
    ...groups,
    { name: "탁상용 (한 장에 네 구역)", sheets: desks },
  ];
  const current = sections
    .flatMap((g) => g.sheets)
    .find((s) => s.id === selected);
  return (
    <main className="wrap print">
      <div className="row qr-head noPrint">
        <h1>QR 인쇄</h1>
        {!!available.length && (
          <Select
            label="상권"
            options={["all", ...available.map((a) => a.id)]}
            labels={areaOptions}
            groups={areaGroups(available.map((a) => a.id))}
            value={area}
            onChange={setArea}
          />
        )}
        {!!zones.length && (
          <MetaList
            items={[
              ["상권", `${areas.length}곳`],
              ["구역", `${zones.length}곳`],
              ["벽 부착용", `${zones.length}장`],
              ["탁상용", `${desks.length}장`],
              [
                "연결 확인",
                <span key="checked" aria-live="polite">
                  {zones.length}곳 중 {count}곳
                </span>,
              ],
            ]}
          />
        )}
        <Button
          className="primary"
          disabled={!zones.length}
          onClick={() => window.print()}
        >
          {area === "all" ? "전체 인쇄" : "선택 인쇄"}
        </Button>
      </div>
      {!q.data ? (
        <Wait q={q} />
      ) : !zones.length ? (
        <EmptyState>인쇄할 구역이 없습니다</EmptyState>
      ) : (
        <>
          <aside className="noPrint print-subtitle">
            <span aria-hidden="true">ⓘ</span>
            <span>
              모든 안내판에 ‘위급하면 112·119로 먼저’ 문구가 인쇄됩니다.
            </span>
          </aside>
          <div className="proofs" data-single={!!current}>
            {sections.map((g, i) => (
              <section className="sheet-group" key={g.name}>
                <header className="row between noPrint">
                  <h2>{g.name}</h2>
                  {i === 0 && (
                    <small>안내판을 누르면 크게 보기·한 장 인쇄</small>
                  )}
                </header>
                {g.sheets.map((s) => (
                  <div
                    key={s.id}
                    className="proof"
                    data-selected={current?.id === s.id}
                  >
                    <Posters
                      sheet={s}
                      verified={s.desk ? undefined : verified}
                    />
                    <Button
                      className="noPrint enlarge"
                      aria-haspopup="dialog"
                      aria-label={s.name + " 미리보기"}
                      onClick={() => select(s.id)}
                    >
                      <span className="sr-only">미리보기</span>
                    </Button>
                  </div>
                ))}
              </section>
            ))}
          </div>
          {current && (
            <Dialog
              title={current.name + " 미리보기"}
              close={() => select(undefined)}
            >
              <Button className="primary" onClick={() => window.print()}>
                이 판만 인쇄
              </Button>
              <Posters sheet={current} />
            </Dialog>
          )}
        </>
      )}
    </main>
  );
}
