"use client";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import { dateTime } from "@/lib/time";
import { Public } from "@/components/public";
import { Card, Wait, Table } from "@/components/ui";
export default function About() {
  const q = useQuery({
    queryKey: ["sources"],
    queryFn: () => result(api.GET("/api/v1/public/data-sources")),
  });
  const d = q.data;
  return (
    <Public wide>
      {(cfg) => (
        <>
          <h1>데이터 출처·개인정보 안내</h1>
          {cfg.features.sandbox && <a href="/try">직접 체험하기</a>}
          {!d ? (
            <Wait q={q} />
          ) : (
            <>
              <p>
                가상 신고 {d.synthetic_report_count}건(합성데이터)이 운영 화면에
                섞여 있습니다. 시연 가게의 상호는 가상입니다.
              </p>
              <Table
                head={["자료 이름", "제공처", "쓰임", "수집 기간"]}
                numeric={[3]}
                cards
                rows={d.sources.map((x) => [
                  <div key={x.id}>
                    <b>{x.name}</b>
                    {x.attribution && (
                      <>
                        {" "}
                        · <span>{x.attribution}</span>
                      </>
                    )}
                  </div>,
                  x.url?.startsWith("https://") ? (
                    <a key={x.id} href={x.url} target="_blank" rel="noreferrer">
                      {x.provider} {x.dataset_id}
                    </a>
                  ) : (
                    x.provider
                  ),
                  x.use,
                  x.period_from ? (
                    <div key={x.id} className="period">
                      <time>{dateTime(x.period_from)}</time> ~{" "}
                      <time>{x.period_to ? dateTime(x.period_to) : "—"}</time>
                    </div>
                  ) : x.kind === "api_on_demand" ? (
                    "요청할 때 호출"
                  ) : (
                    "수집 전"
                  ),
                ])}
              />
              <div className="three privacy">
                {[d.stored, d.not_stored].map((a, i) => (
                  <Card key={i}>
                    <h2>{i ? "저장하지 않는 것" : "저장하는 것"}</h2>
                    {a.map((t) => (
                      <p key={t}>{t}</p>
                    ))}
                  </Card>
                ))}
                <Card>
                  <h2>AI로 보내는 것</h2>
                  {d.ai_services.map((a) => (
                    <p key={a.name}>
                      <b>{a.name}</b> · {a.purpose}
                      <br />
                      {a.sends}
                    </p>
                  ))}
                </Card>
              </div>
            </>
          )}
        </>
      )}
    </Public>
  );
}
