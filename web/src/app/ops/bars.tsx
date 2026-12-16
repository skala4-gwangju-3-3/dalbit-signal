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
    <section>
      <h3>{name}</h3>
      {values.length ? (
        categories ? (
          <div className="bars categories">
            {values.map(([label, n]) => (
              <div key={label}>
                <span>{label}</span>
                <svg
                  viewBox="0 0 100 6"
                  preserveAspectRatio="none"
                  aria-hidden="true"
                >
                  <rect
                    width={(100 * n) / max}
                    height="6"
                    fill="currentColor"
                  />
                </svg>
                <b>{formatNumber(n)}</b>
              </div>
            ))}
          </div>
        ) : (
          <div className="bars">
            {series.map(([label, n], i) => (
              <div key={label} title={`${label}시 · ${formatNumber(n)}건`}>
                <b
                  style={{ gridColumn: i + 1 }}
                  className={
                    n &&
                    n === max &&
                    i === series.findIndex((x) => x[1] === max)
                      ? "peak"
                      : "sr-only"
                  }
                >
                  {formatNumber(n)}
                </b>
                <svg
                  viewBox="0 0 10 50"
                  preserveAspectRatio="none"
                  aria-hidden="true"
                >
                  <rect
                    width="10"
                    height={(50 * n) / max}
                    y={50 - (50 * n) / max}
                    fill="currentColor"
                  />
                </svg>
                <span
                  style={{ gridColumn: i + 1 }}
                  className={i % 3 === 0 ? undefined : "sr-only"}
                >
                  {label}
                </span>
              </div>
            ))}
          </div>
        )
      ) : (
        <small>자료 없음</small>
      )}
    </section>
  );
}
