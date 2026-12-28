import { test, describe, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { login, getMe, logout } from '../src/api/auth.js';
import { apiRequest } from '../src/api/core.js';
import { getAuthToken, getAuthUser, setAuthToken, setAuthUser } from '../src/api/session.js';

const user = { user_id: 'test_analyst', email: 'test@example.invalid', role: 'ANALYST', is_active: true };
const validLogin = { access_token: 'server-issued-token', token_type: 'bearer', user };
const response = (payload, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  headers: { get: () => 'application/json' },
  json: async () => payload
});
const assertSignedOut = () => {
  assert.equal(getAuthToken(), null);
  assert.equal(getAuthUser(), null);
};

describe('A1 — Fail-closed client authentication', () => {
  const originalFetch = globalThis.fetch;
  beforeEach(() => logout());
  afterEach(() => {
    globalThis.fetch = originalFetch;
    logout();
  });

  test('legacy mock login cannot establish an authenticated session', async () => {
    globalThis.fetch = () => assert.fail('Mock login must not issue requests');
    await assert.rejects(login('admin@example.invalid', 'fake', true), /mock authentication is disabled/i);
    assertSignedOut();
  });

  test('legacy mock getMe cannot provide an active profile', async () => {
    globalThis.fetch = () => assert.fail('Mock identity must not issue requests');
    await assert.rejects(getMe(true, 'ADMIN'), /mock authentication is disabled/i);
    assertSignedOut();
  });

  for (const [name, payload] of [
    ['missing token', { ...validLogin, access_token: '' }],
    ['mock token', { ...validLogin, access_token: 'mock_jwt_token_admin' }],
    ['wrong token type', { ...validLogin, token_type: 'other' }],
    ['missing profile', { ...validLogin, user: null }],
    ['inactive profile', { ...validLogin, user: { ...user, is_active: false } }],
    ['unknown role', { ...validLogin, user: { ...user, role: 'OWNER' } }]
  ]) {
    test(`login rejects ${name} and persists no credentials`, async () => {
      globalThis.fetch = async () => response(payload);
      await assert.rejects(login(user.email, 'test-only'), /invalid authentication response/i);
      assertSignedOut();
    });
  }

  test('cached user without token is purged', async () => {
    setAuthUser(user);
    globalThis.fetch = () => assert.fail('No request without a token');
    assert.equal(await getMe(), null);
    assertSignedOut();
  });

  test('old mock token and profile are purged on reload', async () => {
    setAuthToken('mock_jwt_token_admin');
    setAuthUser(user);
    globalThis.fetch = () => assert.fail('No request using an old mock token');
    assert.equal(await getMe(), null);
    assertSignedOut();
  });

  test('unreachable backend clears cached active user and token', async () => {
    setAuthToken('cached-token');
    setAuthUser(user);
    globalThis.fetch = async () => { throw new TypeError('offline'); };
    await assert.rejects(getMe(), /unable to connect/i);
    assertSignedOut();
  });

  test('backend 403 during profile verification clears the session', async () => {
    setAuthToken('cached-token');
    setAuthUser(user);
    globalThis.fetch = async () => response({ detail: 'Forbidden' }, 403);
    await assert.rejects(getMe(), /Forbidden/);
    assertSignedOut();
  });

  test('inactive backend profile cannot restore a cached identity', async () => {
    setAuthToken('cached-token');
    setAuthUser(user);
    globalThis.fetch = async () => response({ ...user, is_active: false });
    await assert.rejects(getMe(), /invalid user profile/i);
    assertSignedOut();
  });

  test('aborted profile verification does not clear a valid session', async () => {
    setAuthToken('active-token');
    setAuthUser(user);
    const controller = new AbortController();
    controller.abort();
    globalThis.fetch = async () => { throw new Error('aborted'); };
    await assert.rejects(getMe(false, undefined, controller.signal), { name: 'AbortError' });
    assert.equal(getAuthToken(), 'active-token');
    assert.deepEqual(getAuthUser(), user);
  });

  test('late login response cannot resurrect a logged-out session', async () => {
    let resolveFetch;
    globalThis.fetch = () => new Promise(resolve => { resolveFetch = resolve; });
    const pending = login(user.email, 'test-only');
    logout();
    resolveFetch(response(validLogin));
    await assert.rejects(pending, /superseded/i);
    assertSignedOut();
  });

  test('late profile response cannot overwrite a newer session', async () => {
    const newer = { ...user, user_id: 'new_user', role: 'REVIEWER' };
    setAuthToken('old-token');
    let resolveFetch;
    globalThis.fetch = () => new Promise(resolve => { resolveFetch = resolve; });
    const pending = getMe();
    logout();
    setAuthToken('new-token');
    setAuthUser(newer);
    resolveFetch(response(user));
    assert.equal(await pending, null);
    assert.equal(getAuthToken(), 'new-token');
    assert.deepEqual(getAuthUser(), newer);
  });

  test('late 401 from previous user cannot log out the next user', async () => {
    setAuthToken('old-token');
    let resolveFetch;
    globalThis.fetch = () => new Promise(resolve => { resolveFetch = resolve; });
    const pending = apiRequest('/api/investigations');
    logout();
    setAuthToken('new-token');
    setAuthUser(user);
    resolveFetch(response({ detail: 'Unauthorized' }, 401));
    await assert.rejects(pending, /Unauthorized/);
    assert.equal(getAuthToken(), 'new-token');
    assert.deepEqual(getAuthUser(), user);
  });

  test('401 for current authenticated request still clears session', async () => {
    setAuthToken('current-token');
    setAuthUser(user);
    globalThis.fetch = async () => response({ detail: 'Expired' }, 401);
    await assert.rejects(apiRequest('/api/investigations'), /Expired/);
    assertSignedOut();
  });
});
