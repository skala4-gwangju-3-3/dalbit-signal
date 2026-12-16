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
  return (
    <section>
      <h3>{name}</h3>
      {values.length ? (
        <div className={categories ? "bars categories" : "bars"}>
          {values.map(([label, n]) => (
            <div key={label}>
              <b>{n}</b>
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
              <span>{label}</span>
            </div>
          ))}
        </div>
      ) : (
        <small>자료 없음</small>
      )}
    </section>
  );
}
