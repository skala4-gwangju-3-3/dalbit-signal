import { NextRequest, NextResponse } from "next/server";
export function proxy(req: NextRequest) {
  const nonce = btoa(crypto.randomUUID());
  const dev = process.env.NODE_ENV === "development";
  // Kakao loads its map script and tiles with protocol-relative URLs.
  const csp = `default-src 'self'; script-src 'self' 'nonce-${nonce}' ${dev ? "'unsafe-eval'" : ""} https://dapi.kakao.com https://t1.daumcdn.net https://t1.kakaocdn.net/mapjsapi/; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://*.daumcdn.net https://*.kakao.com https://*.kakaocdn.net; connect-src 'self' https://*.kakao.com https://*.daumcdn.net ${dev ? "ws://localhost:*" : ""}; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; upgrade-insecure-requests`;
  const headers = new Headers(req.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", csp);
  const res = NextResponse.next({ request: { headers } });
  res.headers.set("Content-Security-Policy", csp);
  res.headers.set("Strict-Transport-Security", "max-age=31536000");
  res.headers.set("X-Content-Type-Options", "nosniff");
  res.headers.set("X-Frame-Options", "DENY");
  res.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  res.headers.set(
    "Permissions-Policy",
    "camera=(), microphone=(), geolocation=()",
  );
  return res;
}
export const config = {
  matcher: [
    "/((?!api/|_next/|fonts/|mockServiceWorker.js|icon.svg|manifest.webmanifest).*)",
  ],
};
