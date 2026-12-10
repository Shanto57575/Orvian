import { defineConfig } from '@playwright/test'

// End-to-end tests drive the real app in Chrome against a mocked API (see e2e/mock-api.ts),
// so they are deterministic and need no backend, database or model keys.
const PORT = 4174

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    // The installed Google Chrome (also present on GitHub's ubuntu runners): no download.
    channel: 'chrome',
    trace: 'retain-on-failure',
  },
  webServer: {
    // The production build, as users get it (no dev-server warm-up or dependency bundling).
    command: `pnpm exec vite build && pnpm exec vite preview --port ${PORT} --strictPort`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
})
