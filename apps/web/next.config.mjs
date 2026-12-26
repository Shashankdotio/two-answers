// Mocked verdicts are a development preview. They must never ship.
if (process.env.NODE_ENV === "production" && process.env.NEXT_PUBLIC_MOCK_EVALUATIONS === "true") {
  throw new Error("NEXT_PUBLIC_MOCK_EVALUATIONS must not be set for a production build or server.");
}

// Vercel Functions reject bodies over 4.5 MB, so a build made there limits uploads to 4 MB.
// UPLOAD_LIMIT_BYTES overrides it either way. Elsewhere there is no extra limit.
const uploadLimit = process.env.UPLOAD_LIMIT_BYTES ?? (process.env.VERCEL ? "4000000" : "");

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  env: { NEXT_PUBLIC_UPLOAD_LIMIT_BYTES: uploadLimit },
  // The /api proxy cuts request bodies at 10 MB by default, below the API's own limit. Keep this
  // equal to DEFAULT_MAX_BODY_BYTES in apps/api/app/protection.py, which still enforces it.
  experimental: { middlewareClientMaxBodySize: "32mb" },
  // Development only: the default corner covers the theme switch in the sidebar.
  devIndicators: { position: "bottom-right" },
  async headers() {
    return [{ source: "/:path*", headers: [
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "X-Frame-Options", value: "DENY" },
      { key: "Referrer-Policy", value: "same-origin" },
      // Partial policy: scripts and styles are not restricted yet (that needs per-request nonces).
      { key: "Content-Security-Policy", value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'self'" },
    ] }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${process.env.API_URL ?? "http://localhost:8000"}/api/:path*` }];
  },
};
export default nextConfig;
