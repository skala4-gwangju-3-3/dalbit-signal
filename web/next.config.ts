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
