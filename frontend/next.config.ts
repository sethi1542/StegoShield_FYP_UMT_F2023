import type { NextConfig } from "next";

const backend = process.env.STEGO_BACKEND_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  experimental: {
    // Allow the existing 1 GiB cover and 64 MiB payload plus multipart headers.
    proxyClientMaxBodySize: 1024 * (1024 + 64 + 1) * 1024,
    proxyTimeout: 15 * 60 * 1000,
  },
  async rewrites() {
    return [
      { source: "/api/auth/:path*", destination: `${backend}/api/auth/:path*` },
      { source: "/api/video/:path*", destination: `${backend}/api/video/:path*` },
      { source: "/api/engine-health", destination: `${backend}/health` },
    ];
  },
};

export default nextConfig;
