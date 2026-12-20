"use client";
import { useState, type FormEvent } from "react";
import { api, result, Problem, csrf } from "@/lib/api/client";
import styles from "./login.module.css";
import { Button, Field, Brand, ErrorState } from "@/components/ui";
export default function Login() {
  const [error, fail] = useState<unknown>();
  const [busy, set] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const f = new FormData(e.currentTarget);
    set(true);
    try {
      const me = await result(
        api.POST("/api/v1/auth/login", {
          headers: csrf,
          body: {
            email: String(f.get("email")),
            password: String(f.get("password")),
          },
        }),
      );
      const next = new URLSearchParams(location.search).get("next") || "";
      location.assign(
        /^\/(m|ops(?:\/(?:print\/qr|signal|system|duty))?)(\?|$)/.test(next)
          ? next
          : ["merchant", "duty"].includes(me.role)
            ? "/m"
            : "/ops",
      );
    } catch (e) {
      fail(e);
      set(false);
    }
  }
  return (
    <>
      <Brand />
      <main className="phone stack">
        <h1>직원 로그인</h1>
        <section className={styles.notice} aria-labelledby="login-only">
          <strong id="login-only">운영진·개발자 전용 로그인이에요</strong>
          <p>
            둘러보려는 분은 직원 계정 없이 ‘둘러보기(체험)’로 화면을 볼 수 있어요.
          </p>
          <div className={styles.actions}>
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <a className="btn big" href="/#howto">
              사용법 영상 보기 →
            </a>
            <a className="btn big" href="/guest">
              화면별로 둘러보기 →
            </a>
          </div>
        </section>
        <form
          className="stack"
          onSubmit={submit}
          onInvalidCapture={(e) => {
            // 브라우저 기본 영어 안내 대신 한국어 안내를 쓴다.
            const el = e.target as HTMLInputElement;
            const name = el.name === "email" ? "이메일" : "비밀번호";
            el.setCustomValidity(
              el.validity.valueMissing
                ? `${name}을 입력해 주세요`
                : el.validity.typeMismatch
                  ? "이메일 형식이 맞지 않아요. 예: name@example.com"
                  : el.validity.tooShort
                    ? "비밀번호는 8자 이상이에요"
                    : "",
            );
          }}
          onInputCapture={(e) => (e.target as HTMLInputElement).setCustomValidity("")}
        >
          <Field
            label="이메일"
            name="email"
            type="email"
            autoComplete="username"
            required
          />
          <Field
            label="비밀번호"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            minLength={8}
            maxLength={128}
          />
          {error != null && (
            <ErrorState error={error}>
              {error instanceof Problem && error.status === 401
                ? "이메일이나 비밀번호가 맞지 않습니다"
                : undefined}
            </ErrorState>
          )}
          <Button
            type="submit"
            className="primary big"
            busy={busy && "로그인 중"}
          >
            로그인
          </Button>
        </form>
        {/* / serves a standalone HTML document, not an App Router page. */}
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a className="foot" href="/">← 처음 화면</a>
      </main>
    </>
  );
}
