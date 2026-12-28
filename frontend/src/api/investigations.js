/**
 * VERIDEX Investigation & Decision Intelligence API
 * Connects to:
 * - POST /api/ask
 * - GET  /api/investigations
 * - GET  /api/investigations/metrics/summary
 * - GET  /api/investigations/{id}
 * - POST /api/investigations/{id}/reassess
 * - GET  /api/investigations/{id}/export
 */

import { apiRequest } from './core.js';

function _rejectMockMode() {
  throw new Error('Mock investigation API mode is disabled. Connect to the authenticated backend API.');
}

/**
 * Executes or continues a natural language decision intelligence investigation.
 * Connects to POST /api/ask
 */
export async function askQuestion(question, maxTurns = 3, useMock = false, investigationId = null, signal = null) {
  if (useMock) _rejectMockMode();

  const payload = {
    question: question.trim(),
    max_turns: maxTurns
  };

  if (investigationId) {
    payload.investigation_id = investigationId;
  }

  return await apiRequest('/api/ask', {
    method: 'POST',
    body: payload,
    signal
  });
}

/**
 * Reassesses multi-scenario robustness for an existing persisted investigation.
 * Connects to POST /api/investigations/{id}/reassess
 */
export async function reassessInvestigation(investigationId, scenarioShiftPct = 10.0, useMock = false, signal = null) {
  if (!investigationId || typeof investigationId !== 'string' || !investigationId.trim()) {
    throw new Error('Investigation ID is required for re-assessment.');
  }
  if (useMock) _rejectMockMode();

  return await apiRequest(`/api/investigations/${encodeURIComponent(investigationId.trim())}/reassess`, {
    method: 'POST',
    body: {
      scenario_shift_pct: Number(scenarioShiftPct)
    },
    signal
  });
}

/**
 * Retrieves full audit details for a specific investigation.
 * Connects to GET /api/investigations/{id}
 */
export async function getInvestigationDetail(investigationId, useMock = false, signal = null) {
  if (!investigationId || typeof investigationId !== 'string' || !investigationId.trim()) {
    throw new Error('Investigation ID is required.');
  }
  if (useMock) _rejectMockMode();

  return await apiRequest(`/api/investigations/${encodeURIComponent(investigationId.trim())}`, {
    method: 'GET',
    signal
  });
}

/**
 * Retrieves a paginated list of persistent investigation summaries with optional search and filters.
 * Connects to GET /api/investigations
 */
export async function listInvestigations(
  limit = 20,
  offset = 0,
  useMock = false,
  search = null,
  status = null,
  robustnessStatus = null,
  ownerId = null,
  signal = null
) {
  if (useMock) _rejectMockMode();

  const queryParams = new URLSearchParams();
  queryParams.append('limit', String(limit));
  queryParams.append('offset', String(offset));
  if (search && search.trim()) queryParams.append('search', search.trim());
  if (status && status.trim()) queryParams.append('status', status.trim());
  if (robustnessStatus && robustnessStatus.trim()) queryParams.append('robustness_status', robustnessStatus.trim());
  if (ownerId && ownerId.trim()) queryParams.append('owner_id', ownerId.trim());

  return await apiRequest(`/api/investigations?${queryParams.toString()}`, {
    method: 'GET',
    signal
  });
}

/**
 * Exports an investigation audit report as structured JSON or Markdown.
 * Connects to GET /api/investigations/{id}/export?format=json|markdown
 */
export async function exportInvestigationReport(investigationId, format = 'json', useMock = false, signal = null) {
  if (!investigationId || typeof investigationId !== 'string' || !investigationId.trim()) {
    throw new Error('Investigation ID is required for report export.');
  }
  if (useMock) _rejectMockMode();

  const fmt = (format || 'json').toLowerCase().trim();
  return await apiRequest(`/api/investigations/${encodeURIComponent(investigationId.trim())}/export?format=${fmt}`, {
    method: 'GET',
    responseType: fmt === 'markdown' ? 'text' : 'json',
    signal
  });
}

/**
 * Downloads the investigation audit report as an attachment in the browser.
 */
export async function downloadInvestigationReport(investigationId, format = 'json', useMock = false) {
  const content = await exportInvestigationReport(investigationId, format, useMock);
  const isJson = format.toLowerCase() === 'json';
  const blob = new Blob(
    [isJson ? JSON.stringify(content, null, 2) : content],
    { type: isJson ? 'application/json' : 'text/markdown;charset=utf-8' }
  );
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${investigationId}_audit_report.${isJson ? 'json' : 'md'}`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

/**
 * Retrieves global investigation metrics summary across the platform.
 * Connects to GET /api/investigations/metrics/summary
 */
export async function getAnalyticsSummary(useMock = false, signal = null) {
  if (useMock) _rejectMockMode();

  return await apiRequest('/api/investigations/metrics/summary', {
    method: 'GET',
    signal
  });
}
