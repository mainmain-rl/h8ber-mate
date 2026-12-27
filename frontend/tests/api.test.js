import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';
import { AxiosError } from 'axios';

const store = new Map();
globalThis.localStorage = {
  getItem: (key) => store.get(key) ?? null,
  setItem: (key, value) => store.set(key, value),
  removeItem: (key) => store.delete(key),
};
globalThis.window = { location: { href: '' } };

const { default: api, authAPI } = await import('../src/services/api.ts');

let refreshCalls;
let refreshStatus;

// Fake server: only accepts the access token "new", each refresh token works once
api.defaults.adapter = async (config) => {
  await new Promise((resolve) => setTimeout(resolve, 5));
  const answer = (status, data = {}) => {
    const response = { status, data, headers: {}, config, statusText: '' };
    if (status >= 400) throw new AxiosError('failed', String(status), config, null, response);
    return response;
  };
  if (config.url === '/auth/login') return answer(401, { detail: 'Incorrect email or password' });
  if (config.url === '/auth/refresh') {
    refreshCalls += 1;
    if (refreshStatus !== 200) return answer(refreshStatus);
    return JSON.parse(config.data).refresh_token === 'r1' ? answer(200, { access_token: 'new', refresh_token: 'r2' }) : answer(401);
  }
  return answer(config.headers.Authorization === 'Bearer new' ? 200 : 401);
};

beforeEach(() => {
  store.clear();
  store.set('access_token', 'expired');
  store.set('refresh_token', 'r1');
  window.location.href = '';
  refreshCalls = 0;
  refreshStatus = 200;
});

test('requests that fail together share one refresh', async () => {
  await Promise.all([api.get('/users'), api.get('/namespaces')]);
  assert.equal(refreshCalls, 1);
  assert.equal(store.get('refresh_token'), 'r2');
  assert.equal(window.location.href, '');
});

test('a dead refresh token is tried once, then the user signs in again', async () => {
  refreshStatus = 401;
  await assert.rejects(api.get('/schedules'));
  assert.equal(refreshCalls, 1);
  assert.equal(store.size, 0);
  assert.equal(window.location.href, '/login');
});

test('the rate limit does not end the session', async () => {
  refreshStatus = 429;
  await assert.rejects(api.get('/schedules'));
  assert.equal(store.get('refresh_token'), 'r1');
  assert.equal(window.location.href, '');
});

test('a wrong password does not reload the login page', async () => {
  store.clear();
  await assert.rejects(authAPI.login({ email: 'a', password: 'b' }), (error) => error.response.status === 401);
  assert.equal(window.location.href, '');
});
