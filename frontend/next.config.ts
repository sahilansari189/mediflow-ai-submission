import type { NextConfig } from "next";
const backend = process.env.MEDIFLOW_API_ORIGIN;
const apiOrigin = backend ? new URL(backend) : undefined;
if (apiOrigin && (apiOrigin.protocol !== "https:" || apiOrigin.username || apiOrigin.password ||
    apiOrigin.pathname !== "/" || apiOrigin.search || apiOrigin.hash)) {
  throw new Error("MEDIFLOW_API_ORIGIN must be the HTTPS origin of the deployed MediFlow API");
}

const config: NextConfig = {
  output: process.env.MEDIFLOW_STANDALONE === "1" ? "standalone" : undefined,
  poweredByHeader: false,
  images: { unoptimized: true },
  devIndicators: false,
  ...(apiOrigin && {
    env: { NEXT_PUBLIC_API_URL: "/mediflow-api/api/v1", NEXT_PUBLIC_DEMO_MODE: "false" },
    async rewrites() {
      return [{ source: "/mediflow-api/api/v1/:path*", destination: apiOrigin.origin + "/api/v1/:path*" }];
    },
  }),
};
export default config;
