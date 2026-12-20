"use client";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useSearchParams } from "next/navigation";
import { api, csrf, Problem, result } from "@/lib/api/client";
import { Brand, Button } from "@/components/ui";
import { rememberNav } from "@/lib/nav-hint";
import Loading from "./loading";
import { guestRoles, residentRole } from "./roles";
import styles from "./guest.module.css";

type Choice = Omit<(typeof guestRoles)[number], "path"> & { path: string };

const gotoHandoff = {
  ...guestRoles.find((item) => item.role === "ops")!,
  path: "/ops?status=escalated",
};
const never = () => () => {};
export default function Guest() {
  // Cards rendered by the server ignore clicks until hydration; keep them disabled until then.
  const hydrated = useSyncExternalStore(
    never,
    () => true,
    () => false,
  );
  const requested = useSearchParams().get("role");
  const [choice, select] = useState<Choice>();
  // 옛 링크(?role=gu): 지자체는 운영에 합쳐졌다. 운영 둘러보기 + 지자체 이관 탭으로 보낸다.
  const found =
    choice ??
    (requested === "gu"
      ? gotoHandoff
      : guestRoles.find(
          (item) =>
            item.role === (requested === "merchant" ? "duty" : requested),
        ));
  // 오늘 밤 민원 위험도에서 온 운영 역할은 신호 화면으로 바로 간다.
  const toSignal =
    useSearchParams().get("to") === "signal" && found?.role === "ops";
  const selected =
    found && toSignal ? { ...found, path: "/ops/signal" } : found;
  // 직원으로 로그인한 채 둘러보기 링크를 누르면 보기 전용 세션이 직원 로그인을 덮어쓴다. 먼저 묻는다.
  const signed = useSigned();
  const [confirmed, confirm] = useState(false);
  if (selected) {
    if (signed === "checking") return <Loading />;
    if (signed !== "none" && !confirmed)
      return <SignedIn signed={signed} go={() => confirm(true)} />;
    return <Enter key={selected.path} choice={selected} />;
  }
  return (
    <>
      <Brand />
      <main className="phone stack">
        <h1>화면별로 둘러보기</h1>
        <p className={styles.intro}>
          <span>보고 싶은 사람의 화면을 고르세요.</span>{" "}
          <span>직원 계정 없이 보기 전용으로 열려요.</span>
        </p>
        <p className={styles.intro}>
          <span>역할을 고르면 위쪽 띠에서 지금 화면 이름</span>{" "}
          <span>(예: 상생지원단 화면 ▾)을 눌러</span>{" "}
          <span>다른 역할로 바꿀 수 있어요.</span>
        </p>
        <div className={styles.choices}>
          <a href={residentRole.path}>
            <strong>{residentRole.name}</strong>
            <small>{residentRole.description}</small>
          </a>
          {guestRoles.map((item) => (
            <Button
              key={item.role}
              disabled={!hydrated}
              onClick={() => select(item)}
            >
              <strong>{item.name}</strong>
              <small>{item.description}</small>
            </Button>
          ))}
        </div>
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a className="foot" href="/">
          ← 처음 화면
        </a>
      </main>
    </>
  );
}

type Signed = "checking" | "none" | "unknown" | { name: string; home: string };

function useSigned(): Signed {
  const [signed, set] = useState<Signed>("checking");
  useEffect(() => {
    let live = true;
    // 공용 api 클라이언트는 401이면 로그인으로 보내므로, 둘러보기 확인은 직접 묻는다
    fetch("/api/v1/me", {
      credentials: "include",
      signal: AbortSignal.timeout(8000),
    })
      .then((r) =>
        r.ok
          ? r.json()
          : r.status < 500 && r.status !== 408 && r.status !== 429
            ? null
            : undefined,
      )
      .then(
        (
          me:
            | {
                read_only?: boolean;
                display_name: string;
                role: string;
              }
            | null
            | undefined,
        ) => {
          if (!live) return;
          // 로그인 안 됨(401 등 4xx)만 '없음'이다. 5xx·429·시간 초과·네트워크 오류는 '모름'이라 확인을 묻는다.
          const staff = me && me.read_only !== true;
          set(
            me === undefined
              ? "unknown"
              : staff
                ? {
                    name: me.display_name,
                    home:
                      me.role === "merchant" || me.role === "duty"
                        ? "/m"
                        : "/ops",
                  }
                : "none",
          );
        },
        () => live && set("unknown"),
      );
    return () => {
      live = false;
    };
  }, []);
  return signed;
}

function SignedIn({
  signed,
  go,
}: {
  signed: Exclude<Signed, "checking" | "none">;
  go: () => void;
}) {
  const known = typeof signed === "object";
  return (
    <>
      <Brand />
      <main className="phone stack">
        <h1>
          {known
            ? "직원 계정으로 로그인돼 있어요"
            : "직원 계정으로 로그인돼 있을 수 있어요"}
        </h1>
        <p>
          {known
            ? `지금 ${signed.name} 계정으로 로그인돼 있어요. `
            : "로그인 상태를 확인하지 못했어요. "}
          둘러보기(보기 전용)로 바꾸면 이 로그인이 풀리고 처리 단추를 쓸 수
          없어요.
        </p>
        <a className="btn primary big" href={known ? signed.home : "/"}>
          내 화면으로 돌아가기
        </a>
        <Button className="big" onClick={go}>
          로그인 풀고 둘러보기
        </Button>
      </main>
    </>
  );
}

function Enter({ choice }: { choice: Choice }) {
  // Strict Mode replays the effect; share only this selection's cookie exchange.
  const pending = useRef<Promise<unknown> | null>(null);
  const [reason, fail] = useState("");
  useEffect(() => {
    if (reason) return;
    let active = true;
    pending.current ??= result(
      api.POST("/api/v1/auth/guest", {
        body: { role: choice.role },
        headers: csrf,
        signal: AbortSignal.timeout(15000),
      }),
    );
    pending.current.then(
      () => {
        // The fragment carries the loading line across the document change.
        if (!active) return;
        // 이동한 첫 화면부터 둘러보기 띠·메뉴 자리를 잡도록 표시 힌트를 남긴다.
        rememberNav({
          role: choice.role,
          guest: true,
          pw: 0,
          ph: 0,
          aw: 0,
          pk: 0,
        });
        window.location.replace(`${choice.path}#guest-opening`);
      },
      (error) => {
        if (!active) return;
        pending.current = null;
        const status = error instanceof Problem && error.status;
        fail(
          status === 429
            ? "요청이 많아요. 잠시 뒤 다시 시도해 주세요."
            : status === 404
              ? "지금은 둘러보기를 운영하지 않아요."
              : "화면을 열지 못했어요. 연결을 확인해 주세요.",
        );
      },
    );
    return () => {
      active = false;
    };
  }, [choice, reason]);
  if (!reason) return <Loading />;
  return (
    <>
      <Brand />
      <main className="phone stack">
        <p role="alert">{reason}</p>
        <Button className="primary big" onClick={() => fail("")}>
          다시 시도
        </Button>
        <a className="foot" href="/guest">
          역할 바꾸기
        </a>
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a className="foot" href="/">
          ← 처음 화면
        </a>
      </main>
    </>
  );
}
