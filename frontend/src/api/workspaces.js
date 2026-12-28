/**
 * VERIDEX Workspace API
 * Connects to:
 * - GET /api/workspaces
 */

import { apiRequest } from './core.js';

/**
 * Fetches authorized workspaces for the authenticated user.
 *
 * @param {AbortSignal|null} signal - Optional abort signal
 * @returns {Promise<Array<Object>>} WorkspaceContext[]
 */
export async function listWorkspaces(signal = null) {
  const data = await apiRequest('/api/workspaces', {
    method: 'GET',
    signal
  });
  return Array.isArray(data) ? data : [];
}
