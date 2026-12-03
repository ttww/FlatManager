import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: "/manager/",
  plugins: [react()],
  server: {
    proxy: { "/api/manager": process.env.MANAGER_API_URL ?? "http://127.0.0.1:8000" },
  },
});
