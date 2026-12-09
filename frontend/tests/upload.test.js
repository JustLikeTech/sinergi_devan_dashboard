import { test } from 'node:test';
import assert from 'node:assert/strict';
import { uploadFile } from '../public/js/lib/upload.js';
import { OFFLINE_MSG, setUnauthorizedHandler } from '../public/js/lib/api.js';

class FakeXHR {
  constructor() { this.upload = {}; FakeXHR.last = this; }
  open(method, url) { this.method = method; this.url = url; }
  send(body) { this.body = body; }
  abort() { this.onabort?.(); }
}
globalThis.XMLHttpRequest = FakeXHR;

const finish = (xhr, status, body) => {
  xhr.status = status;
  xhr.response = typeof body === 'string' ? body : JSON.stringify(body);
  xhr.getResponseHeader = () => null;
  xhr.onload();
};
const fail = async (p) => { try { await p; } catch (e) { return e; } assert.fail('should reject'); };

test('uploadFile resolves parsed json on 201', async () => {
  const { promise } = uploadFile('/api/batches/1/files', new FormData());
  const xhr = FakeXHR.last;
  assert.equal(xhr.method, 'POST');
  assert.equal(xhr.withCredentials, true);
  finish(xhr, 201, { id: 9 });
  assert.deepEqual(await promise, { id: 9 });
});

test('uploadFile bad json on 2xx -> server_error', async () => {
  const { promise } = uploadFile('/x', new FormData());
  finish(FakeXHR.last, 200, '<html>');
  assert.equal((await fail(promise)).code, 'server_error');
});

test('onProgress receives a fraction', () => {
  const seen = [];
  uploadFile('/x', new FormData(), { onProgress: (f) => seen.push(f) });
  FakeXHR.last.upload.onprogress({ lengthComputable: true, loaded: 50, total: 100 });
  assert.deepEqual(seen, [0.5]);
});

test('uploadFile network error -> offline ApiError', async () => {
  const { promise } = uploadFile('/x', new FormData());
  FakeXHR.last.onerror();
  const e = await fail(promise);
  assert.equal(e.status, 0);
  assert.equal(e.code, 'offline');
  assert.equal(e.detail, OFFLINE_MSG);
});

test('uploadFile abort -> aborted', async () => {
  const { promise, abort } = uploadFile('/x', new FormData());
  abort();
  assert.equal((await fail(promise)).code, 'aborted');
});

test('uploadFile 413 keeps code and detail', async () => {
  const { promise } = uploadFile('/x', new FormData());
  finish(FakeXHR.last, 413, { detail: 'Ukuran file melebihi batas 30 MB', code: 'file_too_large' });
  const e = await fail(promise);
  assert.equal(e.code, 'file_too_large');
  assert.equal(e.detail, 'Ukuran file melebihi batas 30 MB');
});

test('uploadFile 401 session_expired calls the handler', async () => {
  const seen = [];
  setUnauthorizedHandler((e) => seen.push(e));
  const { promise } = uploadFile('/x', new FormData());
  finish(FakeXHR.last, 401, { detail: 'Sesi berakhir', code: 'session_expired' });
  await fail(promise);
  assert.equal(seen.length, 1);
  setUnauthorizedHandler(null);
});
