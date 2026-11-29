import type { NextConfig } from "next";

// Static export (web/out/): the page is a client-side app that reads /data/*.json, so it needs no Node server.
// cacheComponents / partialPrefetching are server-rendering features and are left out (see the build notes in the
// implementation record).
const nextConfig: NextConfig = {
  output: "export",
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
