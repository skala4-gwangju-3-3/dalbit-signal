"use client";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import { formatNumber } from "@/lib/number";
import { aiServiceName } from "@/lib/ops-labels";
import { formatTime, periodEnd } from "@/lib/time";
import { Public } from "@/components/public";
import { Card, Wait, Table } from "@/components/ui";

function Provider({ name, id }: { name: string; id: string | null }) {
  // One inline flow inside the flex link. Keep each comma with its code.
  const text = id ? `${name} ${id}` : name;
  return (
    <span className="provider">
      {text.match(/[^\s,]+,?|\s+|,/g)?.map((part, i) =>
        part.trim() ? <span className="unit" key={i}>{part}</span> : part,
      )}
    </span>
  );
}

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
              <ul className="source-summary">
                <li>
                  운영 상권: 성수카페거리, 건대입구역, 사당역, 가로수길,{" "}
                  <span className="unit">창동 신경제 중심지</span>
                </li>
                <li>
                  가상 신고 {formatNumber(d.synthetic_report_count)}건은 성수카페거리와
                  건대입구역에만 있습니다.{" "}
                  <span className="unit">가게 이름은 가상입니다.</span>
                </li>
                <li>운영 지표는 최근 15일간의 신고를 집계합니다.</li>
              </ul>
              <Table
                head={[
                  { label: "자료 이름", width: "27%" },
                  { label: "제공처", width: "22%" },
                  { label: "쓰임", align: "start", width: "29%" },
                  { label: "수집 기간", width: "22%" },
                ]}
                cards
                rows={d.sources.map((x) => [
                  <div key={x.id}>
                    <b>{x.name.replaceAll("·", ", ")}</b>
                    {x.attribution && (
                      <small>
                        출처: <span>{x.attribution}</span>
                      </small>
                    )}
                  </div>,
                  x.url?.startsWith("https://") ? (
                    <a key={x.id} href={x.url} target="_blank" rel="noreferrer">
                      <Provider name={x.provider} id={x.dataset_id} />
                    </a>
                  ) : (
                    <Provider key={x.id} name={x.provider} id={x.dataset_id} />
                  ),
                  x.use.replace(/\s*\([SP]\d+\)/g, "").replaceAll("·", ", "),
                  x.period_from ? (
                    <div key={x.id} className="period">
                      {x.period_to &&
                      Date.parse(x.period_from) === Date.parse(x.period_to) ? (
                        <>
                          <time dateTime={x.period_from}>
                            {formatTime(x.period_from)}
                          </time>
                          <small>1회 수집</small>
                        </>
                      ) : (
                        <>
                          <time dateTime={x.period_from}>
                            {formatTime(x.period_from)} ~
                          </time>
                          <time dateTime={x.period_to ?? undefined}>
                            {x.period_to ? periodEnd(x.period_from, x.period_to) : "—"}
                          </time>
                        </>
                      )}
                    </div>
                  ) : x.id === "kakao" ? (
                    "해당 없음(지도 표시만)"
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
                      <p key={t}>{t.replaceAll("·", ", ")}</p>
                    ))}
                  </Card>
                ))}
                <Card>
                  <h2>AI로 보내는 것</h2>
                  {d.ai_services.map((a) => (
                    <div className="ai-service" key={a.name}>
                      <b>{aiServiceName(a.name)}</b>
                      <ul>
                        {a.purpose.split(/,\s*/).map((item) => (
                          <li key={item}>{item.replaceAll("·", ", ")}</li>
                        ))}
                      </ul>
                      <small>전송 내용: {a.sends}</small>
                    </div>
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
