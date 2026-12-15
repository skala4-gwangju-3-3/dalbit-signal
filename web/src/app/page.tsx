"use client";

import { useEffect, useState } from "react";

type Health = { status: string; checks: { db: string }; region: string; version: string };

export default function Home() {
  const [health, setHealth] = useState<Health | "error" | null>(null);

  useEffect(() => {
    fetch("/api/health", { cache: "no-store" })
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth("error"));
  }, []);

  return (
    <main style={{ padding: 24 }}>
      <p data-testid="health">
        {health === null && "확인 중…"}
        {health === "error" && "서버에 닿지 못했어요"}
        {health && health !== "error" && `서버 ${health.status} · DB ${health.checks.db} · ${health.region}`}
      </p>
    </main>
  );
}
