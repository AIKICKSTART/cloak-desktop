import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

// Stub SVG/PNG/image imports so data.ts loads cleanly under vitest node env.
function stubAssets(): Plugin {
  return {
    name: "stub-assets",
    transform(_code, id) {
      if (/\.(svg|png|jpg|jpeg|gif|webp|ico)$/.test(id)) {
        return { code: "export default '';" };
      }
      return null;
    },
  };
}

export default defineConfig({
  plugins: [stubAssets()],
  test: {
    environment: "node",
    globals: true,
    include: ["src/**/*.test.{ts,tsx}"],
    alias: {
      // Redirect Tauri's native bridge to a no-op stub.
      "@tauri-apps/api/core": new URL(
        "./src/__mocks__/tauri-core.ts",
        import.meta.url,
      ).pathname,
    },
  },
});
