"use client";
import { useState } from "react";
import Link from "next/link";
import { api, result } from "@/lib/api/client";
import type { S } from "@/lib/labels";
import { Public } from "@/components/public";
import { Button, ErrorState, TextArea } from "@/components/ui";
import styles from "./try.module.css";
const stages = [
  "민원 접수",
  "가게 열람·조치",
  "처리반 회신 승인",
  "민원인이 회신 받음",
];
// 단계마다 "누가 → 누구에게" 한 줄.
const flow = {
  start: "민원인 → 가게·처리반: 불편을 민원으로 보냅니다.",
  reported: "가게 → 민원인: 민원을 열었다고 알립니다(열람 확인).",
  acked: "가게 → 민원인: 조치를 마쳤다고 알립니다.",
  resolved: "처리반 → 민원인: 가게 조치를 바탕으로 회신 초안을 만듭니다.",
  drafted: "처리반 → 민원인: 회신을 읽고 승인하면 민원인에게 갑니다.",
  replied: "처리반 → 민원인: 승인한 회신이 도착했습니다.",
} as const;
const sample = "가게 앞에서 음악 소리가 크게 들려요. 소리를 줄여 주세요.";

export default function Sandbox() {
  const [s, set] = useState<S["SandboxState"]>();
  const [text, write] = useState("");
  const [error, fail] = useState<unknown>();
  const [busy, lock] = useState(false);
  const [asked, ask] = useState("");
  const [role, label, action, stage, guide] = s
    ? (
        {
          reported: [
            "가게",
            "열람 확인",
            "ack",
            2,
            "민원인이 보낸 민원을 열어 보세요.",
          ],
          acked: [
            "가게",
            "조치 완료",
            "resolve",
            2,
            "현장에서 조치했다면 조치 완료를 눌러 보세요.",
          ],
          resolved: [
            "처리반",
            "초안 만들기",
            "draft",
            3,
            "민원인에게 보낼 회신 초안을 만들어 보세요.",
          ],
          drafted: [
            "처리반",
            "회신 승인",
            "approve",
            3,
            "회신을 확인하고 승인하세요.",
          ],
          replied: [
            "민원인",
            "다시 체험",
            null,
            4,
            "처리반이 보낸 회신을 확인하세요.",
          ],
        } as const
      )[s.step]
    : ([
        "민원인",
        "보내기",
        null,
        1,
        "불편한 점을 쓰거나 예시를 넣어 보세요.",
      ] as const);
  async function next() {
    lock(true);
    fail(null);
    try {
      if (s && !action) {
        set(undefined);
        write("");
        return;
      }
      if (!s) ask(text.trim());
      const data =
        s && action
          ? await result(
              api.POST("/api/v1/demo/sandbox/{sid}/step", {
                params: {
                  path: { sid: s.sid },
                  header: { "X-Sandbox-Token": s.sandbox_token },
                },
                body: {
                  action,
                  resolve_code: action === "resolve" ? "warned" : undefined,
                  reply_text: action === "approve" ? text : undefined,
                },
              }),
            )
          : await result(
              api.POST("/api/v1/demo/sandbox", { body: { text, lang: "ko" } }),
            );
      set(data);
      if (data.draft) write(data.draft.text);
    } catch (e) {
      fail(e);
    } finally {
      lock(false);
    }
  }
  return (
    <Public>
      {(cfg) => (
        <>
          {cfg.features.sandbox ? (
            <>
              <nav className={styles.top} aria-label="돌아가기">
                {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
                <a className="foot" href="/">← 처음 화면</a>
                <Link className="foot" href="/guest">화면별로 둘러보기</Link>
              </nav>
              <div className="row between">
                <strong>셀프 체험</strong>
                <small aria-live="polite">전체 4단계 중 {stage}단계</small>
              </div>
              <ol className={`journey ${styles.chips}`} aria-label="체험 순서">
                {stages.map((name, i) => (
                  <li
                    key={name}
                    aria-current={stage === i + 1 ? "step" : undefined}
                  >
                    <b>{i + 1}</b>
                    {name}
                  </li>
                ))}
              </ol>
              <div aria-live="polite">
                <h1>지금은 {role} 역할입니다</h1>
                <p className="guide">{guide}</p>
                <p className={styles.flow}>{flow[s?.step ?? "start"]}</p>
              </div>
              {!s && (
                <div className={styles.notice}>
                  <p>
                    <span>연습용 체험입니다.</span>{" "}
                    <span>여기서는 간단한 규칙으로 분류하고 기본 문안으로 회신합니다.</span>{" "}
                    <span>실제 서비스는 AI가 분류하고 처리반이 확인한 회신이 갑니다.</span>{" "}
                    <span>보낸 글은 연습 기록으로 저장되고 실제 가게로 가지 않습니다.</span>
                  </p>
                  <p>
                    <span>이름·전화번호는 쓰지 마세요.</span>{" "}
                    <span>급한 위험은 112·119로 연락하세요.</span>
                  </p>
                </div>
              )}
              {!s && (
                <div className="row between example">
                  <small>가상 민원 예시</small>
                  <Button
                    disabled={busy || !!text.trim()}
                    onClick={() => write(sample)}
                  >
                    예시 문장 넣기
                  </Button>
                </div>
              )}
              {s && (
                <p className="excerpt">
                  <small>민원인이 쓴 글</small>
                  <br />
                  {asked}
                </p>
              )}
              {s && (s.step === "resolved" || s.step === "drafted") && (
                <small>가게가 이미 조치를 마쳤어요. 회신은 그 결과를 민원인에게 알리는 글입니다.</small>
              )}
              {!s || action === "approve" ? (
                <TextArea
                  rows={3}
                  readOnly={busy}
                  label={s ? "회신 글" : "민원 내용"}
                  value={text}
                  onChange={(e) => write(e.target.value)}
                />
              ) : (
                s.step === "replied" && (
                  <p className="excerpt">
                    <small>가게가 조치하고 처리반이 승인한 회신</small>
                    <br />
                    {s.report.reply?.text ?? text}
                  </p>
                )
              )}
              {error != null && <ErrorState error={error} />}
              <Button
                className="primary big"
                busy={busy}
                disabled={!text.trim()}
                onClick={next}
              >
                {label}
              </Button>
              {s?.step === "replied" && (
                <div className={styles.next}>
                  <div>
                    <p>24시간 안에 회신하지 못하면 지자체 이관 목록에 올라가요.</p>
                    <a href="/guest?role=gu">운영 화면에서 지자체 이관 목록 보기</a>
                  </div>
                  <div>
                    <p>상권 전체 신호는 운영 화면에서 봐요.</p>
                    <a href="/guest?role=ops">운영 역할로 둘러보기</a>
                  </div>
                  <a className="foot" href="/signal">오늘 밤 신호 보기 →</a>
                </div>
              )}
            </>
          ) : (
            <h1>지금은 체험을 할 수 없습니다</h1>
          )}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a className="foot" href="/">
            ← 처음 화면
          </a>
        </>
      )}
    </Public>
  );
}
