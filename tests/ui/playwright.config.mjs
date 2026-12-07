import { defineConfig } from '@playwright/test'

// Headless Chromium only. Pages are served by request routing (see harness.mjs): no web server, no port, no network.
// VOICE_MODE_CHROMIUM may point at a Chromium binary when the one Playwright installs is not available.
export default defineConfig({
  testDir: '.',
  testMatch: '*.spec.mjs',
  timeout: 60_000,
  expect: { timeout: 5_000 },
  fullyParallel: true,
  workers: process.env.CI ? 2 : undefined,
  retries: 0, // a retry would hide flakiness; the suite is run repeatedly to measure it instead
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    headless: true,
    reducedMotion: 'reduce',
    locale: 'en-US',
    launchOptions: process.env.VOICE_MODE_CHROMIUM ? { executablePath: process.env.VOICE_MODE_CHROMIUM } : {},
    trace: 'off',
  },
})
