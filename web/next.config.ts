import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  devIndicators: false,
  pageExtensions:
    process.env.NODE_ENV === "development"
      ? ["tsx", "ts", "jsx", "js"]
      : ["tsx", "ts", "js"],
  env: {
    NEXT_PUBLIC_API_MOCKING:
      process.env.NEXT_PUBLIC_API_MOCKING === "on" ? "on" : "off",
  },
  // 파일 이름이 안 바뀌는 정적 파일: 글꼴은 1년, 그림·아이콘은 1일, 스타일·스크립트는 5분 보관한다.
  async headers() {
    const cache = (value: string) => [
      { key: "Cache-Control", value },
    ];
    return [
      {
        source: "/fonts/:path*",
        headers: cache("public, max-age=31536000, immutable"),
      },
      {
        source: "/device/:path*",
        headers: cache("public, max-age=86400, stale-while-revalidate=604800"),
      },
      {
        source: "/:file(mark.svg|mark-light.svg|badge.png|icon-192.png|icon-512.png|maskable.png|apple-touch-icon.png)",
        headers: cache("public, max-age=86400, stale-while-revalidate=604800"),
      },
      {
        source: "/:file(tokens.css|home.css|home-device.css|guide.css|guide.js|home-device.js|home-report.webp)",
        headers: cache("public, max-age=300, stale-while-revalidate=3600"),
      },
    ];
  },
  // 옛 QR·README·발표자료의 /try 주소는 첫 화면의 사용법 영상 칸으로 넘긴다.
  async redirects() {
    return [
      { source: "/try", destination: "/#howto", permanent: true },
      { source: "/try/:path*", destination: "/#howto", permanent: true },
    ];
  },
  async rewrites() {
    return process.env.NODE_ENV === "development" &&
      process.env.NEXT_PUBLIC_API_MOCKING !== "on"
      ? [
          {
            source: "/api/:path*",
            destination: "http://127.0.0.1:8000/api/:path*",
          },
        ]
      : [];
  },
};

export default nextConfig;
