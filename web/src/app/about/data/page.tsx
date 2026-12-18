"use client";
import { useQuery } from "@tanstack/react-query";
import { api, result } from "@/lib/api/client";
import { formatNumber } from "@/lib/number";
import { aiServiceName } from "@/lib/ops-labels";
import { formatTime, periodEnd } from "@/lib/time";
import { WhyLive } from "@/components/why-live";
import Guide from "@/components/guide";
import { publicGuide } from "@/components/guide-text";
import { Public } from "@/components/public";
import { Card, Wait, Table } from "@/components/ui";

// The API and contract fixture describe the same fields in different words.
// Only clarify known phrases; keep new disclosures from the server intact.
function privacyText(text: string) {
  switch (text) {
    case "개인정보를 가린 민원 글(원문은 저장하지 않음)":
    case "가린 민원 글":
    case "개인정보를 정규식으로 가린 민원 글":
    case "전화번호 등 개인정보를 가린 민원 글":
      return "전화번호 등을 자동으로 가린 민원 글";
    case "민원 원문":
      return "전화번호 등을 가리기 전 민원 글의 별도 사본";
    case "민원인 이름·연락처·IP 원본(IP는 해시로만 24시간)":
      return "민원인 이름과 연락처는 별도로 받지 않습니다. 민원 횟수 제한에는 접속 주소(IP)를 그대로 저장하지 않고 변환한 값만 씁니다.";
    case "민원인 이름과 연락처는 별도로 받지 않습니다. 민원 횟수 제한에는 IP 원본 대신 해시값을 씁니다.":
    case "민원인 이름과 전화번호는 받지 않습니다. 민원 횟수 제한에는 IP 원본 대신 해시값을 씁니다.":
      return text.includes("전화번호")
        ? "민원인 이름과 전화번호는 받지 않습니다. 민원 횟수 제한에는 접속 주소(IP)를 그대로 저장하지 않고 변환한 값만 씁니다."
        : "민원인 이름과 연락처는 별도로 받지 않습니다. 민원 횟수 제한에는 접속 주소(IP)를 그대로 저장하지 않고 변환한 값만 씁니다.";
    case "이름·연락처":
      return "민원인 이름과 연락처는 별도로 받지 않습니다.";
    case "개인정보를 가린 민원 글과 민원 유형":
    case "가린 민원 글 요약과 처리 결과 코드. 회신은 사람이 승인한다":
      return "전화번호 등을 자동으로 가린 민원 글과 작성 언어. 회신 초안을 만들 때는 민원 유형과 조치 결과도 보냅니다. 회신은 사람이 승인합니다.";
    default:
      return text.replaceAll("·", ", ");
  }
}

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

// 자료 번호가 둘 이상이면(OA-18655, OA-18656) 번호마다 자기 페이지로 연결한다.
function Provider2({ name, id, url }: { name: string; id: string | null; url: string }) {
  const m = url.match(/^(https:\/\/data\.seoul\.go\.kr\/dataList\/)OA-\d+(\/.*)$/);
  const codes = id?.match(/OA-\d+/g) ?? [];
  if (!m || !id || codes.length < 2) return null;
  return (
    <span className="provider">
      <span className="unit">{name}</span>{" "}
      {id.split(/(OA-\d+)/).map((part, i) =>
        /^OA-\d+$/.test(part) ? (
          <a key={i} className="unit" href={`${m[1]}${part}${m[2]}`} target="_blank" rel="noreferrer">{part}</a>
        ) : (
          part.trim() && <span className="unit" key={i}>{part}</span>
        ),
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
    <>
    <Guide text={publicGuide.data} />
    <Public wide>
      {(cfg) => (
        <>
          <h1>데이터 출처·개인정보 안내</h1>
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a href="/#howto">사용법 영상 보기 →</a>
          {!d ? (
            <Wait q={q} />
          ) : (
            <>
              {cfg.features.yajang && <WhyLive question />}
              <ul className="source-summary">
                <li>
                  운영 상권: 성수카페거리, 건대입구역, 사당역, 가로수길,{" "}
                  <span className="unit">창동 신경제 중심지</span>
                </li>
                {cfg.features.yajang && <li>
                  달빛야장 1기 6곳(2026년 9월 선정): 건대맛의거리·사당오락·사당1동·세로수길·창동상점가는{" "}
                  <span className="unit">가까운 실시간 장소의 인구를 빌려 쓰고,</span>{" "}
                  <span className="unit">상봉은 평소 패턴(실시간 아님)입니다.</span>
                </li>}
                <li>
                  가상 민원 {formatNumber(d.synthetic_report_count)}건은{" "}
                  {cfg.features.yajang
                    ? "실시간 상권 5곳과 달빛야장 1기 6곳에 나뉘어 있습니다."
                    : "성수카페거리와 건대입구역에만 있습니다."}{" "}
                  <span className="unit">가게 이름은 가상입니다.</span>
                </li>
                <li>운영 지표는 최근 15일간의 민원을 집계합니다.</li>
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
                  x.url?.startsWith("https://") && Provider2({ name: x.provider, id: x.dataset_id, url: x.url }) ? (
                    <div key={x.id}>{Provider2({ name: x.provider, id: x.dataset_id, url: x.url })}</div>
                  ) : x.url?.startsWith("https://") ? (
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
              <div>
                <h2>민원 글의 개인정보</h2>
                <p>
                  전화번호, 주민번호, 이메일, 차량번호, 계좌번호는 형식을 인식하면
                  자동으로 가립니다.
                </p>
                <p>
                  이름은 자동으로 가리지 않아 서버에 저장되거나 AI에 전송될 수 있습니다.
                  AI가 개인정보로 의심하면 상생지원단이 확인해 가립니다.
                </p>
                <p>
                  작성 중인 글은 이 브라우저에 임시 저장합니다. 접수 후에는 임시
                  저장한 글을 지우고 내 민원 조회 주소를 남깁니다.
                </p>
              </div>
              <div className="three privacy">
                {[d.stored, d.not_stored].map((a, i) => (
                  <Card key={i}>
                    <h2>{i ? "서버에 저장하지 않는 것" : "서버에 저장하는 것"}</h2>
                    {a.map((t) => (
                      <p key={t}>{privacyText(t)}</p>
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
                      <small>전송 내용: {privacyText(a.sends)}</small>
                    </div>
                  ))}
                </Card>
              </div>
            </>
          )}
          {/* / serves a standalone HTML document, not an App Router page. */}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a className="foot" href="/">← 처음 화면</a>
        </>
      )}
    </Public>
    </>
  );
}
