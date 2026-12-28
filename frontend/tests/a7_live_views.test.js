import { test, describe } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { listWorkspaces } from '../src/api/workspaces.js';
import {
  askQuestion,
  reassessInvestigation,
  getInvestigationDetail,
  listInvestigations,
  exportInvestigationReport,
  getAnalyticsSummary
} from '../src/api/investigations.js';
import { PRESET_QUESTIONS } from '../src/constants/prompts.js';
import { VeridexApiError } from '../src/api/core.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const readSrc = (rel) => fs.readFileSync(path.join(__dirname, '..', 'src', rel), 'utf8');

describe('A7 — Live Frontend Views & API Contracts', () => {
  test('listWorkspaces fetches GET /api/workspaces and handles errors', async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async (url, options) => {
      assert.equal(url, '/api/workspaces');
      assert.equal(options.method, 'GET');
      return {
        ok: true,
        status: 200,
        headers: { get: () => 'application/json' },
        json: async () => [{ workspace_id: 'ws_live_1', name: 'Analytics Team', role: 'OWNER' }]
      };
    };
    try {
      const list = await listWorkspaces();
      assert.equal(list.length, 1);
      assert.equal(list[0].workspace_id, 'ws_live_1');

      globalThis.fetch = async () => ({
        ok: false,
        status: 401,
        headers: { get: () => 'application/json' },
        json: async () => ({ detail: 'Unauthorized' })
      });
      await assert.rejects(
        async () => listWorkspaces(),
        (err) => err instanceof VeridexApiError && err.status === 401
      );
    } finally {
      globalThis.fetch = originalFetch;
    }
  });

  test('PRESET_QUESTIONS live in constants/prompts.js and QuestionInput no longer imports mockData', () => {
    assert.ok(Array.isArray(PRESET_QUESTIONS) && PRESET_QUESTIONS.length >= 3);
    const qi = readSrc('components/QuestionInput.jsx');
    assert.equal(qi.includes('mockData'), false);
    assert.ok(qi.includes('constants/prompts.js'));
  });

  test('investigations API client removes mockData import and rejects mock mode', async () => {
    const invApi = readSrc('api/investigations.js');
    assert.equal(invApi.includes('mockData'), false);
    await assert.rejects(() => askQuestion('q', 2, true), /Mock investigation API mode is disabled/);
    await assert.rejects(() => reassessInvestigation('inv_1', 10, true), /Mock investigation API mode is disabled/);
    await assert.rejects(() => getInvestigationDetail('inv_1', true), /Mock investigation API mode is disabled/);
    await assert.rejects(() => listInvestigations(10, 0, true), /Mock investigation API mode is disabled/);
    await assert.rejects(() => exportInvestigationReport('inv_1', 'json', true), /Mock investigation API mode is disabled/);
    await assert.rejects(() => getAnalyticsSummary(true), /Mock investigation API mode is disabled/);
  });

  test('A5 & A7 components contain zero fabricated IDs, mock defaults, or dangerouslySetInnerHTML', () => {
    const reviewPanel = readSrc('components/HumanReviewPanel.jsx');
    assert.equal(reviewPanel.includes('inv_mock_123456'), false);
    assert.equal(reviewPanel.includes('reviewerIdInput'), false);
    assert.ok(reviewPanel.includes('authenticated-reviewer-display'));

    const reviewApi = readSrc('api/review.js');
    assert.equal(reviewApi.includes('getMockReviewResponse'), false);
    assert.equal(reviewApi.includes('reviewer_id:'), false);

    const overview = readSrc('components/views/OverviewView.jsx');
    assert.equal(overview.includes('recentInvestigations.length > 0 ? 100'), false);
    assert.ok(overview.includes('setOverviewError'));

    const decision = readSrc('components/views/DecisionView.jsx');
    assert.equal(decision.includes("['ev_fact_1']"), false);
    assert.equal(decision.includes("'usr_analyst_01'"), false);
    assert.equal(decision.includes("'0.90'"), false);
    assert.equal(decision.includes('1 - idx * 0.25'), false);
    assert.equal(decision.includes('val * 1.2'), false);
    assert.ok(decision.includes('rankings[0]?.candidate_id'));
    assert.ok(decision.includes('cand.candidate_id'));
    assert.ok(decision.includes('No ranked candidates returned by the backend.'));
    assert.ok(decision.includes('recommendation?.limitations'));

    const robustnessView = readSrc('components/views/RobustnessView.jsx');
    assert.equal(robustnessView.includes("robustness.status || 'STABLE'"), false);
    assert.equal(robustnessView.includes('inv_active'), false);
    assert.equal(robustnessView.includes('usr_analyst_01'), false);
    assert.equal(robustnessView.includes('±${shiftPct}% perturbation'), false);
    assert.ok(robustnessView.includes('rankings[0]?.candidate_id'));

    const detail = readSrc('components/views/InvestigationDetailView.jsx');
    assert.equal(detail.includes('14.2'), false);
    assert.equal(detail.includes("metadata?.robustness_status || 'STABLE'"), false);
    assert.equal(detail.includes("['ev_fact_1']"), false);
    assert.equal(detail.includes('usr_analyst_01'), false);
    assert.equal(detail.includes('8f9a2b1c4e7d3f5a'), false);
    assert.equal(detail.includes('inv_active'), false);
    assert.ok(detail.includes('missing persisted investigation ID'));

    const evidenceView = readSrc('components/views/EvidenceExplorerView.jsx');
    assert.equal(evidenceView.includes('14.2'), false);
    assert.equal(evidenceView.includes('8f9a2b1c4e7d3f5a'), false);

    const invWorkspace = readSrc('components/views/InvestigationWorkspaceView.jsx');
    assert.equal(invWorkspace.includes('14.2'), false);
    assert.equal(invWorkspace.includes('a3f9c21e'), false);
    assert.equal(invWorkspace.includes('2026-09-30 14:12:03'), false);
    assert.equal(invWorkspace.includes('usr_analyst_01'), false);
    assert.equal(invWorkspace.includes('inv_active'), false);
    assert.equal(invWorkspace.includes('toolCalls.length || 6'), false);

    const workspace = readSrc('components/views/WorkspaceView.jsx');
    assert.equal(workspace.includes('dangerouslySetInnerHTML'), false);
    assert.equal(workspace.includes('Math.random'), false);
    assert.equal(workspace.includes('...prototypeE'), false);
    assert.equal(workspace.includes('inv_0142'), false);
    assert.equal(workspace.includes('a3f9…c21e'), false);
    assert.equal(workspace.includes("'0.6 s'"), false);
    assert.equal(workspace.includes('usr_analyst_01'), false);

    const robustnessCard = readSrc('components/RobustnessCard.jsx');
    assert.equal(robustnessCard.includes('inv_mock_123456'), false);

    const execSummary = readSrc('components/ExecutiveSummary.jsx');
    assert.equal(execSummary.includes('inv_mock_123456'), false);
    assert.equal(execSummary.includes("metadata.robustness_status || 'STABLE'"), false);

    const settings = readSrc('components/views/SettingsView.jsx');
    assert.equal(settings.includes('Acme Retail'), false);
    assert.equal(settings.includes('ws_7f3a91c2'), false);
    assert.equal(settings.includes('setTimeout'), false);
    assert.ok(settings.includes('listWorkspaces'));

    const app = readSrc('App.jsx');
    assert.equal(app.includes('workspaceName="Default Workspace"'), false);
    assert.equal(app.includes('invIdToSend || "inv_active"'), false);
    assert.ok(app.includes('listWorkspaces'));
  });
});
