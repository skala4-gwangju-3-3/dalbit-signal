import type { ReactNode } from "react";
import { cookies } from "next/headers";
import Queries from "@/components/queries";
import { NavHintProvider } from "@/components/nav-hint";
import { NAV_COOKIE, parseNavHint } from "@/lib/nav-hint";

// 직원 화면 공통 틀: 직전 접속의 표시 힌트를 읽어 첫 HTML부터 같은 상단 메뉴 자리를 그린다.
export default async function StaffShell({ children }: { children: ReactNode }) {
  const hint = parseNavHint((await cookies()).get(NAV_COOKIE)?.value);
  return (
    <Queries>
      <NavHintProvider hint={hint}>{children}</NavHintProvider>
    </Queries>
  );
}
