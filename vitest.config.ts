import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    globals: true,
    environment: "node",
    // Only the pure logic modules are unit-tested. Components that import
    // @decky/ui need the live Steam client globals and are covered by the
    // manual smoke test in docs/TESTING.md instead.
    include: ["src/lib/**/*.test.ts"],
  },
});
