import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

// Two pages: the recruiter app (index.html) and the candidate interview (interview.html).
// `npm run build` writes them to ../src/web/dist, which FastAPI serves.
// `npm run dev` proxies API calls to the backend on port 8000.
const api = "http://localhost:8000";
const proxied = ["/jobs", "/candidates", "/mailbox", "/invitations", "/samples", "/health",
  "/evaluation", "/interview/graph", "/recordings", "/vendor"];

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: resolve(__dirname, "../src/web/dist"),
    emptyOutDir: true,
    chunkSizeWarningLimit: 800,
    rollupOptions: {
      input: { index: resolve(__dirname, "index.html"), interview: resolve(__dirname, "interview.html") },
    },
  },
  server: {
    proxy: {
      ...Object.fromEntries(proxied.map((path) => [path, api])),
      "/ws": { target: api, ws: true },
    },
  },
});
