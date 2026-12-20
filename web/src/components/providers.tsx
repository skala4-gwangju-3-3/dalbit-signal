"use client";
import { useEffect, useState, type ReactNode } from "react";
import { preinit } from "react-dom";
import { usePathname } from "next/navigation";
import HelpClose from "./help-close";
import { useWords } from "./language";
let warned = false;
export default function Providers({ children }: { children: ReactNode }) {
  const [offline, setOffline] = useState(false);
  // 접수·내 민원 화면에서는 고른 언어로 안내한다. 직원 화면은 한국어 그대로.
  const t = useWords(/^\/[rs]\//.test(usePathname()));
  useEffect(() => {
    // The HTML shell uses local fonts. Keep the large unicode-range sheet cacheable.
    preinit("/fonts/pretendardvariable-dynamic-subset.css", {
      as: "style",
      fetchPriority: "low",
    });
    if (!warned) {
      console.log(
        "%c멈추세요!",
        "font-size:32px;color:#B42318;font-weight:bold",
        "누가 여기에 무언가를 붙여 넣으라고 했다면 사기입니다. 붙여 넣은 코드는 내 계정으로 실행됩니다.",
      );
      warned = true;
    }
    const update = () => setOffline(!navigator.onLine);
    update();
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  return (
    <>
      <HelpClose />
      {process.env.NEXT_PUBLIC_API_MOCKING === "on" && (
        <div className="mock noPrint" role="note">
          목 자료
        </div>
      )}
      {offline && (
        <div role="alert" className="banner red">
          {t("인터넷 연결을 확인해 주세요")}
        </div>
      )}
      {children}
    </>
  );
}
