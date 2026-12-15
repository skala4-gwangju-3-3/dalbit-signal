"use client";
import { useState } from "react";
import { api, result } from "@/lib/api/client";
import type { S } from "@/lib/labels";
import { Public } from "@/components/public";
import { Badge, Button, ErrorState, TextArea, StepBar } from "@/components/ui";
export default function Sandbox() {
  const [s, set] = useState<S["SandboxState"]>();
  const [text, write] = useState("");
  const [error, fail] = useState<unknown>();
  const [busy, lock] = useState(false);
  const [role, label, action] = s
    ? (
        {
          reported: ["가게", "열람", "ack"],
          acked: ["가게", "조치 완료", "resolve"],
          resolved: ["당번", "초안 만들기", "draft"],
          drafted: ["당번", "승인", "approve"],
          replied: ["주민", "다시 체험", null],
        } as const
      )[s.step]
    : (["주민", "보내기", null] as const);
  async function next() {
    lock(true);
    fail(null);
    try {
      if (s && !action) {
        set(undefined);
        write("");
        return;
      }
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
      {(cfg) =>
        cfg.features.sandbox ? (
          <>
            <div>
              <Badge tone="yellow">체험용</Badge>
            </div>
            <h1>지금은 {role} 역할입니다</h1>
            {s && <StepBar report={s.report} />}
            {!s || action === "approve" ? (
              <TextArea
                label={s ? "회신 글" : "신고 내용"}
                value={text}
                onChange={(e) => write(e.target.value)}
              />
            ) : (
              <p>{s.report.reply?.text ?? text}</p>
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
          </>
        ) : (
          <h1>지금은 체험을 할 수 없습니다</h1>
        )
      }
    </Public>
  );
}
