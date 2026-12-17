import { formatNumber } from "@/lib/number";

export default function Bars({
  name,
  values,
  categories = false,
}: {
  name: string;
  categories?: boolean;
  values: [string, number][];
}) {
  const max = Math.max(1, ...values.map((x) => x[1]));
  const counts = new Map(values);
  const series = Array.from({ length: 24 }, (_, hour): [string, number] => [
    String(hour),
    counts.get(String(hour)) ?? 0,
  ]);
  return (
    <section className={categories ? undefined : "hour-chart"}>
      <h3>{name}</h3>
      {values.length ? (
        categories ? (
          <div className="bars categories">
            {values.map(([label, n]) => (
              <div key={label}>
                <span>{label}</span>
                <svg aria-hidden="true">
                  {n > 0 && (
                    <rect
                      width={`${(100 * n) / max}%`}
                      height="100%"
                      fill="currentColor"
                    />
                  )}
                </svg>
                <b>{formatNumber(n)}</b>
              </div>
            ))}
          </div>
        ) : (
          <div className="bars">
            {series.map(([label, n], i) => {
              const title = `${label}시 ${formatNumber(n)}건`;
              const peak =
                n === max && i === series.findIndex((x) => x[1] === max);
              return (
                <div key={label} role="img" aria-label={title} title={title}>
                  <b className={peak ? "peak" : "sr-only"}>{formatNumber(n)}</b>
                  {n > 0 && (
                    <svg
                      style={{ height: `${(100 * n) / max}%` }}
                      aria-hidden="true"
                    >
                      <title>{title}</title>
                      <rect width="100%" height="100%" fill="currentColor" />
                    </svg>
                  )}
                  <span className={i % 3 === 0 ? undefined : "sr-only"}>
                    {label}시
                  </span>
                </div>
              );
            })}
          </div>
        )
      ) : (
        <small>자료 없음</small>
      )}
    </section>
  );
}
