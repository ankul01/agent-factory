import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return [{ source: "/install.sh", destination: "/install" }];
  },
};

export default nextConfig;
