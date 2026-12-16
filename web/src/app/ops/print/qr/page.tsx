"use client";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, useRef } from "react";
import { getAreas } from "@/lib/api/client";
import { Staff } from "@/components/staff";
import { Button, Wait, EmptyState, ErrorState } from "@/components/ui";
export default function Page() {
  return <Staff allow={["ops"]}>{() => <Print />}</Staff>;
}
type Zone = { name: string; qr_token?: string | null };
function Code({ zone }: { zone: Zone }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [msg, set] = useState("");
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
        set("이 브라우저는 자동 확인을 지원하지 않습니다");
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
function Print() {
  const q = useQuery({ queryKey: ["areas"], queryFn: getAreas });
  const zones = q.data?.areas.flatMap((a) => a.zones.filter((z) => z.qr_token));
  return (
    <main className="wrap print">
      <div className="row between noPrint">
        <h1>QR 인쇄</h1>
        <Button className="primary" onClick={() => window.print()}>
          인쇄
        </Button>
      </div>
      {!zones ? (
        <Wait q={q} />
      ) : !zones.length ? (
        <EmptyState>인쇄할 구역이 없습니다</EmptyState>
      ) : (
        <>
          <h2 className="noPrint print-subtitle">구역별 안내판</h2>
          {zones.map((z) => (
            <div className="sheet" key={z.id}>
              <Code zone={z} />
            </div>
          ))}
          <h2 className="noPrint">탁상용 · 한 장에 네 구역</h2>
          {Array.from({ length: Math.ceil(zones.length / 4) }, (_, i) => (
            <div className="sheet desk" key={i}>
              {zones.slice(i * 4, i * 4 + 4).map((z) => (
                <Code key={z.id} zone={z} />
              ))}
            </div>
          ))}
        </>
      )}
    </main>
  );
}
