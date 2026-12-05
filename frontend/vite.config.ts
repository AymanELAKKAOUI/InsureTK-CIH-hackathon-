import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The UI calls /api/*; Vite forwards it to the FastAPI backend, so no CORS setup is needed.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: true, rewrite: (p) => p.replace(/^\/api/, "") },
      // Insurer portal talks straight to the mock insurer (its own system, separate from InsureTK/CIH).
      "/insurer": { target: "http://127.0.0.1:4030", changeOrigin: true, rewrite: (p) => p.replace(/^\/insurer/, "") },
    },
  },
});
