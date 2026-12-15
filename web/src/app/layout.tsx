import type { ReactNode } from "react";

import { headers } from "next/headers";
import Providers from "@/components/providers";
import "../../public/fonts/pretendardvariable-dynamic-subset.css";
import "./globals.css";
export const metadata = {
  title: "달빛신호등",
  description: "우리 동네 밤 불편 신고와 처리 소식",
  robots: { index: false, follow: false },
};
export const viewport = { viewportFit: "cover", themeColor: "#1E2A4A" };

export default async function RootLayout({
  children,
}: {
  children: ReactNode;
}) {
  await headers();
  return (
    <html lang="ko">
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
