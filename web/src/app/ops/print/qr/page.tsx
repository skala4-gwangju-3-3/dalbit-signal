"use client";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, useRef } from "react";
import { getAreas } from "@/lib/api/client";
import { Staff } from "@/components/staff";
import { Button, Wait, EmptyState, ErrorState, Dialog } from "@/components/ui";
export default function Page() {
  return <Staff allow={["ops"]}>{() => <Print />}</Staff>;
}
type Zone = { name: string; qr_token?: string | null };
function Code({ zone }: { zone: Zone }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [msg, set] = useState("주소 확인 중");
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
      if (!detector) {
        set("주소 확인 필요 · 휴대폰으로 확인하세요");
        return;
      }
      try {
        const hits = await new detector({ formats: ["qr_code"] }).detect(
          canvas,
        );
        set(
          hits.some((h) => h.rawValue === url)
            ? "주소 확인 완료"
            : "주소를 다시 확인하세요",
        );
      } catch {
        set("휴대폰으로 주소를 확인하세요");
      }
    }
    void generate().catch(fail);
    return () => {
      live = false;
    };
  }, [url, attempt]);
  return (
    <section className="poster">
      <b>달빛신호등</b>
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
      <small className="noPrint">{msg}</small>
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
function Posters({ sheet }: { sheet: Sheet }) {
  return (
    <div className={sheet.desk ? "sheet desk" : "sheet"}>
      {sheet.zones.map((z) => (
        <Code key={z.qr_token} zone={z} />
      ))}
    </div>
  );
}
function Print() {
  const q = useQuery({ queryKey: ["areas"], queryFn: getAreas });
  const [selected, select] = useState<string>();
  const areas =
    q.data?.areas
      .map((a) => ({ ...a, zones: a.zones.filter((z) => z.qr_token) }))
      .filter((a) => a.zones.length) ?? [];
  const zones = areas.flatMap((a) => a.zones);
  const groups = areas.map((a) => ({
    name: a.name,
    sheets: a.zones.map((z) => ({
      id: z.id,
      name: z.name,
      zones: [z],
      desk: false,
    })),
  }));
  const desks = Array.from({ length: Math.ceil(zones.length / 4) }, (_, i) => ({
    id: `desk-${i}`,
    name: `탁상용 ${i + 1}`,
    zones: zones.slice(i * 4, i * 4 + 4),
    desk: true,
  }));
  const sections = [
    ...groups,
    { name: "탁상용 · 한 장에 네 구역", sheets: desks },
  ];
  const current = sections
    .flatMap((g) => g.sheets)
    .find((s) => s.id === selected);
  return (
    <main className="wrap print">
      <div className="row between noPrint">
        <div className="row">
          <h1>QR 인쇄</h1>
          {!!zones.length && (
            <p>
              상권 {areas.length}곳 · 구역 {zones.length}곳 ·{" "}
              <span className="unit">
                벽 부착용 {zones.length}장 + 탁상용 {desks.length}장
              </span>
            </p>
          )}
        </div>
        <Button
          className="primary"
          disabled={!zones.length}
          onClick={() => window.print()}
        >
          전체 인쇄
        </Button>
      </div>
      {!q.data ? (
        <Wait q={q} />
      ) : !zones.length ? (
        <EmptyState>인쇄할 구역이 없습니다</EmptyState>
      ) : (
        <>
          <small className="noPrint print-subtitle">
            안내판을 선택하면 크게 보거나 한 장씩 인쇄할 수 있습니다. 위급하면
            112·119로 먼저 신고하세요.
          </small>
          <div className="proofs" data-single={!!current}>
            {sections.map((g) => (
              <section className="sheet-group" key={g.name}>
                <h2 className="noPrint">{g.name}</h2>
                {g.sheets.map((s) => (
                  <div
                    key={s.id}
                    className="proof"
                    data-selected={current?.id === s.id}
                  >
                    <Posters sheet={s} />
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
