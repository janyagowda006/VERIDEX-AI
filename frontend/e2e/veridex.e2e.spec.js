import { test, expect } from '@playwright/test';
import path from 'node:path';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const VALID_CSV = path.join(__dirname, 'fixtures', 'sample_e2e.csv');
const INVALID_TXT = path.join(__dirname, 'fixtures', 'invalid_file.txt');
const API_BASE = process.env.E2E_API_BASE_URL || 'http://127.0.0.1:8000';

async function loginThroughUi(page, email, password) {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: /Sign In to Decision Intelligence/i })).toBeVisible();
  await page.locator('#login-email').fill(email);
  await page.locator('#login-password').fill(password);
  await page.getByRole('button', { name: /Sign In to VERIDEX/i }).click();
  await expect(page.getByRole('complementary', { name: /Main application sidebar/i })).toBeVisible();
}

async function logoutThroughUi(page) {
  await page.getByRole('button', { name: 'Sign out', exact: true }).click();
  await expect(page.getByRole('heading', { name: /Sign In to Decision Intelligence/i })).toBeVisible();
}

async function navClick(page, label) {
  await page
    .getByRole('navigation', { name: 'Primary navigation' })
    .getByRole('button', { name: label, exact: true })
    .click();
}

async function apiLogin(request, email, password) {
  const res = await request.post(`${API_BASE}/api/auth/login`, {
    data: { email, password },
  });
  expect(res.status()).toBe(200);
  const body = await res.json();
  expect(body.access_token).toBeTruthy();
  return body.access_token;
}

test.describe('VERIDEX-AI V2 — A10.1 End-to-End Platform Validation', () => {
  let createdInvestigationId = null;
  let rejectionInvestigationId = null;

  test('1. Unauthenticated protection and invalid login handling', async ({ page, request }) => {
    // Backend rejects unauthenticated access to protected endpoints
    const unauth = await request.get(`${API_BASE}/api/investigations`);
    expect(unauth.status()).toBe(401);

    // UI shows LoginModal and rejects wrong credentials
    await page.goto('/');
    await expect(page.getByRole('heading', { name: /Sign In to Decision Intelligence/i })).toBeVisible();
    await page.locator('#login-email').fill('analyst@veridex.ai');
    await page.locator('#login-password').fill('wrong_password_e2e');
    await page.getByRole('button', { name: /Sign In to VERIDEX/i }).click();
    await expect(page.getByRole('alert')).toBeVisible();
    await expect(page.getByRole('heading', { name: /Sign In to Decision Intelligence/i })).toBeVisible();
  });

  test('2. Full Analyst journey: login, upload validation, ask, evidence, robustness, history, audit, export, logout', async ({ page }) => {
    // Login as Alice Analyst
    await loginThroughUi(page, 'analyst@veridex.ai', 'password123');
    await expect(page.getByText(/Alice Analyst/i).first()).toBeVisible();

    // Navigate to Data Sources: reject invalid upload format
    await navClick(page, 'Data Sources');
    await expect(page.getByRole('heading', { name: /Connected Business Data Sources/i })).toBeVisible();
    await page.locator('#datasetFileInput').setInputFiles(INVALID_TXT);
    await expect(page.getByRole('alert')).toContainText(/Invalid format/i);

    // Upload real valid CSV dataset to backend
    await page.locator('#datasetFileInput').setInputFiles(VALID_CSV);
    await page.getByRole('button', { name: /Upload & Ingest Dataset/i }).click();
    await expect(page.locator('.message-success')).toContainText(/Successfully ingested 'sample_e2e.csv'/i);

    // Navigate to Investigations and submit an analytical question
    await navClick(page, 'Investigations');
    const questionBox = page.getByLabel('Investigation question');
    await expect(questionBox).toBeVisible();
    await questionBox.fill('What is our gross revenue by region for E2E verification?');
    await page.getByRole('button', { name: 'Run Investigation' }).click();

    // Wait for live backend answer & tool completion
    await expect(page.getByText(/Investigation complete/i)).toBeVisible({ timeout: 25_000 });

    // Inspect Evidence view
    await navClick(page, 'Evidence');
    await expect(page.getByRole('region', { name: /Evidence/i }).first()).toBeVisible();

    // Inspect Decisions view
    await navClick(page, 'Decisions');
    await expect(page.getByRole('region', { name: /Decision/i }).first()).toBeVisible();

    // Inspect History and open persisted investigation detail audit view
    await navClick(page, 'History');
    await expect(page.getByRole('heading', { name: /Investigation Audit History/i })).toBeVisible();
    const searchInput = page.getByLabel('Search investigations');
    await searchInput.fill('E2E verification');
    await expect(page.getByText(/E2E verification/i).first()).toBeVisible();
    await page.getByText(/E2E verification/i).first().click();

    // Verify Investigation Detail Audit view loads
    await expect(page.getByRole('region', { name: /Investigation Detail Audit/i })).toBeVisible();
    const crumbText = (await page.locator('.crumb-context').textContent())?.trim() || '';
    expect(crumbText).toBeTruthy();
    expect(crumbText).not.toBe('unsaved investigation');
    createdInvestigationId = crumbText;

    // Analyst cannot approve/review (RBAC read-only banner)
    await expect(page.getByText(/Review Privileges Required/i)).toBeVisible();
    await expect(page.getByRole('button', { name: 'Submit Review Decision' })).toBeDisabled();

    // Logout enforces protected route gate
    await logoutThroughUi(page);
    await page.goto('/');
    await expect(page.getByRole('heading', { name: /Sign In to Decision Intelligence/i })).toBeVisible();
  });

  test('3. Reviewer approval, rejection, and audit report exports persist server-side', async ({ page, request }) => {
    expect(createdInvestigationId).toBeTruthy();

    // Create a second investigation as Analyst via real API for REJECTED workflow test
    const analystToken = await apiLogin(request, 'analyst@veridex.ai', 'password123');
    // Analyst cannot export audit packages (RBAC: REVIEWER/AUDITOR/ADMIN only)
    const analystExp = await request.get(`${API_BASE}/api/investigations/${createdInvestigationId}/export?format=json`, {
      headers: { Authorization: `Bearer ${analystToken}` },
    });
    expect(analystExp.status()).toBe(403);

    const askRes = await request.post(`${API_BASE}/api/ask`, {
      headers: { Authorization: `Bearer ${analystToken}` },
      data: { question: 'What is revenue by category for E2E rejection?', max_turns: 3, use_mock: false },
    });
    expect(askRes.status()).toBe(200);
    const askBody = await askRes.json();
    rejectionInvestigationId = askBody.investigation_id || askBody.metadata?.investigation_id;
    expect(rejectionInvestigationId).toBeTruthy();

    // Sign in as Bob Reviewer and approve first investigation
    await loginThroughUi(page, 'reviewer@veridex.ai', 'password123');
    await navClick(page, 'History');
    await page.getByLabel('Search investigations').fill('E2E verification');
    await page.getByText(/E2E verification/i).first().click();
    await expect(page.getByRole('region', { name: /Investigation Detail Audit/i })).toBeVisible();

    await page.getByRole('button', { name: /APPROVED/i }).click();
    await page.locator('#reviewNotesInput').fill('Verified revenue evidence in Playwright E2E.');
    await page.getByRole('button', { name: 'Submit Review Decision' }).click();
    await expect(page.locator('.message-success')).toContainText(/APPROVED/i);

    // Export JSON report as authorized REVIEWER
    const jsonDownloadPromise = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Export JSON' }).click();
    const jsonDownload = await jsonDownloadPromise;
    const jsonPath = await jsonDownload.path();
    const jsonContent = JSON.parse(fs.readFileSync(jsonPath, 'utf-8'));
    expect(jsonContent.veridex_report_version).toBe('1.0');
    expect(jsonContent.investigation_id || jsonContent.investigation?.investigation_id).toBe(createdInvestigationId);

    // Export Markdown report as authorized REVIEWER
    const mdDownloadPromise = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Export Markdown' }).click();
    const mdDownload = await mdDownloadPromise;
    const mdPath = await mdDownload.path();
    const mdContent = fs.readFileSync(mdPath, 'utf-8');
    expect(mdContent.length).toBeGreaterThan(20);
    expect(mdContent).toContain(createdInvestigationId);

    // Verify persistence via direct backend read
    const detailRes = await request.get(`${API_BASE}/api/investigations/${createdInvestigationId}`, {
      headers: { Authorization: `Bearer ${analystToken}` },
    });
    expect(detailRes.status()).toBe(200);
    const detailBody = await detailRes.json();
    expect(detailBody.latest_review?.review_status).toBe('APPROVED');
    expect(detailBody.latest_review?.reviewer_id).toBe('usr_reviewer_01');

    // Now reject the second investigation via UI
    await navClick(page, 'History');
    await page.getByLabel('Search investigations').fill('E2E rejection');
    await page.getByText(/E2E rejection/i).first().click();
    await page.getByRole('button', { name: /REJECTED/i }).click();
    await page.locator('#reviewNotesInput').fill('Insufficient supporting evidence for approval.');
    await page.getByRole('button', { name: 'Submit Review Decision' }).click();
    await expect(page.locator('.message-success')).toContainText(/REJECTED/i);

    await logoutThroughUi(page);
  });

  test('4. Cross-user and cross-workspace isolation enforced across API and UI', async ({ page, request }) => {
    expect(createdInvestigationId).toBeTruthy();
    const outsiderToken = await apiLogin(request, 'outsider@veridex.ai', 'password123');
    const authHeader = { Authorization: `Bearer ${outsiderToken}` };

    // Direct API attempts from outsider workspace must fail closed (403/404)
    for (const [method, url] of [
      ['get', `${API_BASE}/api/investigations/${createdInvestigationId}`],
      ['get', `${API_BASE}/api/investigations/${createdInvestigationId}/export?format=json`],
      ['get', `${API_BASE}/api/investigations/${createdInvestigationId}/report`],
      ['post', `${API_BASE}/api/investigations/${createdInvestigationId}/reassess`],
      ['post', `${API_BASE}/api/investigations/${createdInvestigationId}/review`],
    ]) {
      const res = await request[method](url, {
        headers: authHeader,
        ...(method === 'post' ? { data: { review_status: 'APPROVED', shift_pct: 10 } } : {}),
      });
      expect([403, 404]).toContain(res.status());
    }

    // Outsider UI History must not display Analyst's investigation
    await loginThroughUi(page, 'outsider@veridex.ai', 'password123');
    await navClick(page, 'History');
    await page.getByLabel('Search investigations').fill('E2E verification');
    await expect(page.getByText(/E2E verification/i)).toHaveCount(0);
    await logoutThroughUi(page);
  });

  test('5. Backend/AI provider error handling and session expiry enforcement', async ({ page }) => {
    await loginThroughUi(page, 'analyst@veridex.ai', 'password123');

    // Simulate transient AI provider / backend 502 error on /api/ask
    await page.route('**/api/ask', (route) =>
      route.fulfill({
        status: 502,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'AI provider temporarily unavailable (E2E fault test).' }),
      })
    );
    await navClick(page, 'Investigations');
    await page.getByLabel('Investigation question').fill('Trigger simulated AI failure');
    await page.getByRole('button', { name: 'Run Investigation' }).click();
    await expect(page.getByText(/AI provider temporarily unavailable/i)).toBeVisible();
    await page.unroute('**/api/ask');

    // Simulate session expiry (401) on protected API call -> forces re-authentication modal
    await page.route('**/api/investigations*', (route) =>
      route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Token expired' }),
      })
    );
    await navClick(page, 'History');
    await expect(page.getByRole('heading', { name: /Sign In to Decision Intelligence/i })).toBeVisible();
    await page.unroute('**/api/investigations*');
  });
});
