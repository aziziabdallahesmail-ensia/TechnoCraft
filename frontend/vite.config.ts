import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Dev server: /api/* is proxied to the TechnoCraft backend (prefix stripped), exactly like
// nginx does in Docker. Set VITE_PROXY_TARGET if the backend is not on 127.0.0.1:8000.
// The proxy attaches API_TOKEN (from the environment or the root .env) so the console needs no sign-in.
export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, "..", ""), ...process.env };
  const token = env.API_TOKEN;
  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        "/api": {
          target: env.VITE_PROXY_TARGET || "http://127.0.0.1:8000",
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ""),
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        },
      },
    },
  };
});
