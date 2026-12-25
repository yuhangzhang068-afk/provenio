import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 本地优先：开发时把 /api 代理到本机后端；构建产物为纯静态文件。
export default defineConfig({
  plugins: [react()],
  // 自托管字体与设计素材（docs/design/fonts 作为 publicDir，构建时随静态资源输出）。
  publicDir: new URL("../docs/design/fonts", import.meta.url).pathname,
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8790",
        changeOrigin: true,
      },
    },
  },
  preview: {
    port: 4173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8790",
        changeOrigin: true,
      },
    },
  },
  build: {
    target: "es2022",
    // 体积预算：首屏 JS gzip ≤ 300 KB（B5 实测）。
    chunkSizeWarningLimit: 400,
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom"],
          query: ["@tanstack/react-query"],
        },
      },
    },
  },
});
