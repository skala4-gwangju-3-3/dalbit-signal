import type { ReactNode } from "react";
export function MetaList({
  items,
  summary = false,
}: {
  items: [string, ReactNode, ReactNode?][];
  summary?: boolean;
}) {
  return (
    <dl className={summary ? "meta-list summary-strip" : "meta-list"}>
      {items.map(
        ([label, value, note]) =>
          value != null && (
            <div key={label}>
              <dt>{label}</dt>{" "}
              <dd>
                {value}
                {note && <small>{note}</small>}
              </dd>
            </div>
          ),
      )}
    </dl>
  );
}
