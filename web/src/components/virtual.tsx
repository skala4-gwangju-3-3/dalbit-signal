import { Virtuoso } from "react-virtuoso";
import type { Rows } from "./list";
export default function Virtual({ items, render, scrollParent }: Rows) {
  return (
    <Virtuoso
      customScrollParent={scrollParent}
      style={scrollParent ? undefined : { height: "50dvh" }}
      data={items}
      computeItemKey={(_, r) => r.id}
      itemContent={(_, r) => <article>{render(r)}</article>}
    />
  );
}
