import type { NextConfig } from "next";

// On Vercel the API is its own project. HELMOS_API_ORIGIN (for example
// https://helmos-api.vercel.app) proxies /api/* there, so the browser only ever talks to
// this origin and the API URL in the bundle stays "" (same origin).
const apiOrigin = process.env.HELMOS_API_ORIGIN?.replace(/\/+$/, "");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  async rewrites() {
    return apiOrigin ? [{ source: "/api/:path*", destination: `${apiOrigin}/api/:path*` }] : [];
  },
};

export default nextConfig;
