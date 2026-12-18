import { Brand } from "@/components/ui/brand";

export default function NotFound() {
  return (
    <>
      <Brand />
      <main className="phone stack">
        <h1>페이지를 찾을 수 없어요</h1>
        <p>주소를 확인하거나 안내판의 QR 코드를 다시 찍어 주세요.</p>
        {/* / serves a standalone HTML document, not an App Router page. */}
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a className="btn primary big" href="/">
          처음 화면으로
        </a>
      </main>
    </>
  );
}
