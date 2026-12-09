import { test } from 'node:test';
import assert from 'node:assert/strict';
import { api, apiPage, responseError, ApiError, setUnauthorizedHandler, OFFLINE_MSG, SERVER_MSG } from '../public/js/lib/api.js';

const json = (body, status = 200, headers = {}) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } });
const stub = (fn) => { globalThis.fetch = fn; };
const fail = async (p) => { try { await p; } catch (e) { return e; } assert.fail('should reject'); };

test('api returns json', async () => {
  let call;
  stub(async (url, opts) => { call = { url, opts }; return json({ ok: 1 }); });
  const out = await api('/api/x', { method: 'POST', json: { a: 1 } });
  assert.deepEqual(out, { ok: 1 });
  assert.equal(call.opts.credentials, 'same-origin');
  assert.equal(call.opts.method, 'POST');
  assert.equal(call.opts.body, '{"a":1}');
  assert.equal(call.opts.headers['Content-Type'], 'application/json');
});

test('api 204 returns null', async () => {
  stub(async () => new Response(null, { status: 204 }));
  assert.equal(await api('/api/x', { method: 'DELETE' }), null);
});

test('api error carries code, detail, errors, retryAfter', async () => {
  const body = { detail: 'Akun dikunci sementara', code: 'account_locked' };
  stub(async () => json(body, 423, { 'Retry-After': '299' }));
  const e = await fail(api('/api/auth/login'));
  assert.ok(e instanceof ApiError);
  assert.equal(e.status, 423);
  assert.equal(e.code, 'account_locked');
  assert.equal(e.retryAfter, 299);
  assert.deepEqual(e.body, body);
  const errors = [{ field: 'password', detail: 'x', code: 'password_no_upper' }];
  stub(async () => json({ detail: 'Ada kolom', code: 'validation_error', errors }, 422));
  const e2 = await fail(api('/api/x'));
  assert.deepEqual(e2.errors, errors);
  assert.equal(e2.retryAfter, null);
});

test('api offline -> ApiError offline', async () => {
  stub(async () => { throw new TypeError('Failed to fetch'); });
  const e = await fail(api('/api/x'));
  assert.equal(e.status, 0);
  assert.equal(e.code, 'offline');
  assert.equal(e.detail, OFFLINE_MSG);
});

test('api non-json error', async () => {
  stub(async () => new Response('<html>', { status: 502, headers: { 'Content-Type': 'text/html' } }));
  const e = await fail(api('/api/x'));
  assert.equal(e.code, 'server_error');
  assert.equal(e.detail, SERVER_MSG);
});

test('api 401 session_expired calls handler', async () => {
  const seen = [];
  setUnauthorizedHandler((e) => seen.push(e));
  stub(async () => json({ detail: 'Sesi berakhir', code: 'session_expired' }, 401));
  const e = await fail(api('/api/me'));
  assert.equal(seen.length, 1);
  assert.equal(seen[0], e);
  await fail(api('/api/me', { token: 't' }));
  assert.equal(seen.length, 1);
  stub(async () => json({ detail: 'Salah', code: 'invalid_credentials' }, 401));
  await fail(api('/api/auth/login'));
  assert.equal(seen.length, 1);
  setUnauthorizedHandler(null);
});

test('api token sends bearer', async () => {
  let h;
  stub(async (u, o) => { h = o.headers; return json({}); });
  await api('/api/x', { token: 'abc' });
  assert.equal(h.Authorization, 'Bearer abc');
});

test('api form leaves content-type unset', async () => {
  let o;
  stub(async (u, opts) => { o = opts; return json({}); });
  const fd = new FormData();
  await api('/api/x', { method: 'POST', form: fd });
  assert.equal(o.body, fd);
  assert.equal(o.headers['Content-Type'], undefined);
});

test('api 2xx non-json body becomes a clear ApiError', async () => {
  stub(async () => new Response('<html>ok</html>', { status: 200, headers: { 'Content-Type': 'text/html' } }));
  const e = await fail(api('/api/x'));
  assert.equal(e.code, 'server_error');
  assert.equal(e.detail, SERVER_MSG);
});

test('apiPage returns items and total', async () => {
  stub(async () => json([{ id: 1 }, { id: 2 }], 200, { 'X-Total-Count': '37' }));
  assert.deepEqual(await apiPage('/api/fields'), { items: [{ id: 1 }, { id: 2 }], total: 37 });
  stub(async () => json([{ id: 1 }]));
  assert.equal((await apiPage('/api/fields')).total, 1);
});

test('responseError calls the handler for session_expired unless a token is given', () => {
  const seen = [];
  setUnauthorizedHandler((e) => seen.push(e));
  const body = { detail: 'Sesi berakhir', code: 'session_expired' };
  const e = responseError(401, body, null);
  assert.equal(e.code, 'session_expired');
  assert.equal(seen.length, 1);
  responseError(401, body, null, { token: 'x' });
  assert.equal(seen.length, 1);
  setUnauthorizedHandler(null);
});

test('apiPage tolerates 204 and non-array bodies', async () => {
  stub(async () => new Response(null, { status: 204 }));
  assert.deepEqual(await apiPage('/api/fields'), { items: [], total: 0 });
  stub(async () => json({ a: 1 }));
  assert.deepEqual(await apiPage('/api/fields'), { items: [], total: 0 });
});
