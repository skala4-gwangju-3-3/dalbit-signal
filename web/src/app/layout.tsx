import type { ReactNode } from "react";
import { chunkRecoverScript } from "@/lib/chunk-recover";

import { headers } from "next/headers";
import Providers from "@/components/providers";
import "./globals.css";
export const metadata = {
  title: "달빛신호등",
  icons: { icon: "/icon.svg", apple: "/apple-touch-icon.png" },
  description: "우리 동네 밤 불편 민원과 처리 소식",
  robots: { index: false, follow: false },
};
export const viewport = { viewportFit: "cover", themeColor: "#0f1320" };

export default async function RootLayout({
  children,
}: {
  children: ReactNode;
}) {
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  return (
    <html lang="ko">
      <head>
        {/* Must run before hydration: the missing chunk may contain React itself. */}
        {process.env.NODE_ENV === "production" && (
          <script
            nonce={nonce}
            dangerouslySetInnerHTML={{
              __html: chunkRecoverScript,
            }}
          />
        )}
      </head>
      <body>
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
