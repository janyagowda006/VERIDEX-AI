import { defineConfig } from '@playwright/test';

const frontendPort = Number(process.env.E2E_FRONTEND_PORT || 4173);
const backendPort = Number(process.env.E2E_BACKEND_PORT || 8000);
const baseURL = process.env.E2E_BASE_URL || `http://127.0.0.1:${frontendPort}`;
const apiBaseURL = process.env.E2E_API_BASE_URL || `http://127.0.0.1:${backendPort}`;
const pythonBin = process.env.E2E_PYTHON_BIN || 'python';
const useExistingServers = process.env.E2E_USE_EXISTING_SERVERS === 'true';

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 45_000,
  expect: {
    timeout: 10_000,
  },
  reporter: [
    ['list'],
    ['html', { outputFolder: 'playwright-report', open: 'never' }],
  ],
  use: {
    baseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: process.env.CI ? 'retain-on-failure' : 'off',
    ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}),
  },
  projects: [
    {
      name: 'chromium',
      use: {
        browserName: 'chromium',
      },
    },
  ],
  webServer: useExistingServers
    ? undefined
    : [
        {
          command: `"${pythonBin}" ../backend/scripts/e2e_server.py`,
          url: `${apiBaseURL}/health`,
          timeout: 60_000,
          reuseExistingServer: !process.env.CI,
          env: {
            ...process.env,
            E2E_BACKEND_PORT: String(backendPort),
          },
        },
        {
          command: `npm run preview -- --host 127.0.0.1 --port ${frontendPort} --strictPort`,
          url: baseURL,
          timeout: 30_000,
          reuseExistingServer: !process.env.CI,
        },
      ],
});
