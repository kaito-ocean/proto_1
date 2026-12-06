import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Served by proto_1's backend at /app (backend/app/main.py). In development, `npm run dev` proxies /api to a backend
// started with PROTO_1_PORT=8765.
export default defineConfig({
  base: "/app/",
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
});
