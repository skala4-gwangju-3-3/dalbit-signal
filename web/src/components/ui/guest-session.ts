"use client";
import { createContext } from "react";

export const GuestSession = createContext<{
  busy: boolean;
  logout: (to: "/" | "/login") => void;
} | null>(null);
