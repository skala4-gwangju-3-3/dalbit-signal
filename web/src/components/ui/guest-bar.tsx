"use client";
import { useContext, useEffect } from "react";
import { QueryClientContext } from "@tanstack/react-query";
import { guestRoles } from "@/app/guest/roles";
import { useNavHint } from "@/components/nav-hint";
import guestStyles from "@/app/guest/bar.module.css";
import type { S } from "@/lib/labels";
import { GuestSession } from "./guest-session";

// ui/index.tsx에서 떼어 냈다. 민원인 화면(/r, /s)이 직원용 둘러보기 띠 코드를 첫 로드에 싣지 않게 하려는 것이다.
export function GuestBar() {
  const guest = useContext(GuestSession);
  const hint = useNavHint();
  // Staff owns the query and re-renders this bar when the session arrives.
  const session = useContext(QueryClientContext)?.getQueryState<S["Me"]>(["me"]);
  useEffect(() => {
    if (guest && location.hash === "#guest-opening")
      history.replaceState(history.state, "", location.pathname + location.search);
  }, [guest]);
  const pending = session?.status === "pending";
  // 세션이 오기 전에도 직전 둘러보기 띠 자리를 먼저 잡아, 헤더가 아래로 밀리지 않게 한다(표시만).
  const role = session?.data?.role ?? (pending && hint?.guest ? hint.role : undefined);
  const bar = guest || (pending && hint?.guest);
  const choice = guestRoles.find((item) => item.role === (role === "merchant" ? "duty" : role));
  return (
    <>
      {bar && (
        <aside className={`guest-bar noPrint ${guestStyles.bar}`} aria-label="둘러보기">
          <strong className={guestStyles.tag}>데모 체험</strong>
          {choice ? (
            <button
              type="button"
              className={guestStyles.role}
              aria-label="역할 바꾸기"
              disabled={guest?.busy}
              onClick={() => guest && window.location.replace("/guest")}
            >
              {choice.name} 화면 <span aria-hidden="true">▾</span>
            </button>
          ) : (
            <span className={guestStyles.role} aria-hidden="true" />
          )}
          {choice && <span className={guestStyles.desc}>{choice.description}</span>}
          <span className={guestStyles.note}>처리·회신은 직원만 할 수 있어요</span>
          <button
            type="button"
            className={guestStyles.home}
            disabled={guest?.busy}
            onClick={() => guest?.logout("/")}
          >
            처음으로
          </button>
        </aside>
      )}
      {pending && (
        <div id="guest-opening" className={`wrap ${guestStyles.opening}`}>
          <p className="skeleton" role="status">
            열고 있어요…
          </p>
        </div>
      )}
    </>
  );
}
