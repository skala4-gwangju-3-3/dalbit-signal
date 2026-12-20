"use client";
import { createContext } from "react";
// 시민 화면(Public)이 고른 언어의 번역 함수. 직원 화면에는 없으니 한국어 그대로 나온다.
export const Words = createContext<(s: string) => string>((s) => s);
