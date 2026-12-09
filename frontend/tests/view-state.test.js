import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ApiError, OFFLINE_MSG } from '../public/js/lib/api.js';
import { stateForError, canEdit, failText, RENDER_MSG } from '../public/js/lib/view-state.js';

test('stateForError', () => {
  assert.deepEqual(stateForError(new ApiError(403, 'forbidden', 'Akses ditolak')),
    { kind: 'forbidden', title: 'Akses ditolak', body: 'Data ini milik pengguna lain.' });
  const miss = stateForError(new ApiError(404, 'not_found', 'x'));
  assert.equal(miss.kind, 'missing');
  assert.equal(miss.title, 'Data tidak ditemukan');
  const off = stateForError(new ApiError(0, 'offline', OFFLINE_MSG));
  assert.equal(off.kind, 'offline');
  assert.equal(off.body, OFFLINE_MSG);
  assert.equal(stateForError(new ApiError(500, 'server_error', 'Rusak')).body, 'Rusak');
  assert.equal(stateForError(new TypeError('x')).kind, 'error');
});

test('canEdit', () => {
  assert.equal(canEdit({ user_id: 5 }, { id: 5 }), true);
  assert.equal(canEdit({ owner_id: 5 }, { id: 6 }), false);
  assert.equal(canEdit({ requested_by: 6 }, { id: 6 }), true);
});

test('failText separates API errors from render bugs', (t) => {
  t.mock.method(console, 'error', () => {});
  assert.equal(failText(new ApiError(500, 'server_error', 'Server sibuk')), 'Server sibuk');
  assert.equal(failText(new TypeError('x is undefined')), RENDER_MSG);
});
