import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    // study app (?study): the backend (backend/study_api.py) runs on :8000 in development
    proxy: { "/api": process.env.STUDY_API_URL ?? "http://127.0.0.1:8000" },
  },
});
