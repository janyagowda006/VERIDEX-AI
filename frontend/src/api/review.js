/**
 * VERIDEX Human-in-the-Loop Review API
 * Connects to:
 * - POST /api/investigations/{id}/review
 */

import { apiRequest } from './core.js';

/**
 * Submits a persistent Human-in-the-Loop review decision.
 * Requires REVIEWER or ADMIN role. Self-review is rejected by backend.
 * Reviewer identity is derived strictly server-side from the authenticated JWT;
 * client-supplied reviewerId is ignored and never transmitted.
 *
 * @param {string} investigationId - Persistent investigation identifier
 * @param {'APPROVED'|'REJECTED'|'FLAGGED'} reviewStatus - Review decision
 * @param {string|null} _reviewerId - Deprecated/ignored (server derives identity from JWT)
 * @param {string|null} reviewNotes - Optional reviewer comments or rationale
 * @param {boolean} useMock - Deprecated; mock review fabrication is disabled
 * @param {AbortSignal|null} signal - Optional abort signal
 * @returns {Promise<Object>} InvestigationDetailResponse
 */
export async function submitReview(
  investigationId,
  reviewStatus,
  _reviewerId = null,
  reviewNotes = null,
  useMock = false,
  signal = null
) {
  const cleanId = typeof investigationId === 'string' ? investigationId.trim() : '';
  if (!cleanId) {
    throw new Error('Investigation ID is required for review submission.');
  }

  const cleanStatus = (reviewStatus || '').toUpperCase().trim();
  if (!['APPROVED', 'REJECTED', 'FLAGGED'].includes(cleanStatus)) {
    throw new Error(`Invalid review status '${reviewStatus}'. Must be APPROVED, REJECTED, or FLAGGED.`);
  }

  if (useMock) {
    throw new Error('Mock review submission is disabled. Connect to the authenticated backend API to record reviews.');
  }

  return await apiRequest(`/api/investigations/${encodeURIComponent(cleanId)}/review`, {
    method: 'POST',
    body: {
      review_status: cleanStatus,
      review_notes: reviewNotes && typeof reviewNotes === 'string' ? reviewNotes.trim() || null : null
    },
    signal
  });
}

