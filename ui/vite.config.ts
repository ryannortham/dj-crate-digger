import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { gzipSync } from "node:zlib";
import { fileURLToPath } from "node:url";
export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    {
      name: "precompress-assets",
      apply: "build",
      enforce: "post",
      async writeBundle(output, bundle) {
        if (!output.dir) return;
        for (const asset of Object.values(bundle)) {
          if (!/\.(js|css)$/.test(asset.fileName)) continue;
          const path = join(output.dir, asset.fileName);
          const content = await readFile(path);
          if (content.length >= 1024) {
            await writeFile(path + ".gz", gzipSync(content, { level: 6 }));
          }
        }
      },
    },
  ],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  build: {
    outDir: "../crate_digger/interfaces/api/static",
    emptyOutDir: true,
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            {
              name: "react",
              test: /node_modules\/(react|react-dom|scheduler)\//,
            },
          ],
        },
      },
    },
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
    },
  },
  test: {
    pool: "vmThreads",
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
