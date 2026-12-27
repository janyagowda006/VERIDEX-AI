/**
 * VERIDEX Authentication API. Identity is always provided by the real backend.
 */
import { apiRequest } from './core.js';
import { setAuthToken, setAuthUser, clearAuthToken, getAuthToken } from './session.js';

const ROLES = new Set(['ANALYST', 'REVIEWER', 'AUDITOR', 'ADMIN']);
let authAttempt = 0;

function validProfile(user) {
  return Boolean(
    user &&
    typeof user.user_id === 'string' && user.user_id.trim() &&
    typeof user.email === 'string' && user.email.trim() &&
    ROLES.has(user.role) &&
    user.is_active === true
  );
}

function validToken(token) {
  return typeof token === 'string' && Boolean(token.trim()) &&
    !token.startsWith('mock_jwt_token_');
}

function superseded() {
  return new Error('Authentication request was superseded. Please sign in again.');
}

/** Mock auth is intentionally rejected, including legacy callers. */
export async function login(email, password, useMock = false) {
  if (useMock) {
    throw new Error('Offline mock authentication is disabled.');
  }
  const attempt = ++authAttempt;
  clearAuthToken();

  try {
    const result = await apiRequest('/api/auth/login', {
      method: 'POST',
      body: { email: (email || '').trim(), password },
      skipAuth: true
    });

    if (attempt !== authAttempt) throw superseded();

    if (!validToken(result?.access_token) ||
        result?.token_type?.toLowerCase?.() !== 'bearer' ||
        !validProfile(result?.user)) {
      throw new Error('Invalid authentication response from the backend.');
    }

    setAuthToken(result.access_token);
    setAuthUser(result.user);
    return result;
  } catch (err) {
    if (attempt === authAttempt) clearAuthToken();
    throw err;
  }
}

/** Validate stored identity using the server, never cached or mock roles. */
export async function getMe(useMock = false, _devRole = 'ANALYST', signal = null) {
  if (useMock) {
    throw new Error('Offline mock authentication is disabled.');
  }

  const token = getAuthToken();
  const attempt = authAttempt;
  if (!validToken(token)) {
    clearAuthToken();
    return null;
  }

  try {
    const user = await apiRequest('/api/auth/me', { method: 'GET', signal });
    if (signal?.aborted || attempt !== authAttempt || getAuthToken() !== token) {
      return null;
    }
    if (!validProfile(user)) {
      throw new Error('Invalid user profile returned by the backend.');
    }
    setAuthUser(user);
    return user;
  } catch (err) {
    // An aborted or superseded request must not invalidate a newer session.
    if (!signal?.aborted && attempt === authAttempt && getAuthToken() === token) {
      clearAuthToken();
    }
    if (err.status === 401) return null;
    throw err;
  }
}

export function logout() {
  ++authAttempt;
  clearAuthToken();
}
