"use client";
import dynamic from "next/dynamic";
import type { ReactNode } from "react";
import type { S } from "@/lib/labels";
import { EmptyState } from "./ui";
const Large = dynamic(() => import("./virtual"));
export type Rows = {
  items: S["ReportCore"][];
  render: (r: S["ReportCore"]) => ReactNode;
  scrollParent?: HTMLElement;
};
export function List({ items, render, scrollParent }: Rows) {
  return items.length > 200 ? (
    <Large items={items} render={render} scrollParent={scrollParent} />
  ) : items.length ? (
    <div className="listing">
      {items.map((r) => (
        <article key={r.id}>{render(r)}</article>
      ))}
    </div>
  ) : (
    <EmptyState />
  );
}
