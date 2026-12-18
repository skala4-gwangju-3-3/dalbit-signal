"use client";
import { createContext, useContext, type ReactNode } from "react";
import type { NavHint } from "@/lib/nav-hint";

const Hint = createContext<NavHint | null>(null);
export const useNavHint = () => useContext(Hint);
export function NavHintProvider({ hint, children }: { hint: NavHint | null; children: ReactNode }) {
  return <Hint.Provider value={hint}>{children}</Hint.Provider>;
}
