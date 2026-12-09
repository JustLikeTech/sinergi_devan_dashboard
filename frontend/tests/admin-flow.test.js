import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ApiError } from '../public/js/lib/api.js';
import {
  ADMIN_FORBIDDEN, adminState, auditDetailText, auditQuery, auditRow, filtersFromSearch, reportSections,
  SETTING_FORMS, READONLY_SETTINGS, settingInputs, settingValue, userActions, userQuery, userRow,
} from '../public/js/lib/admin-flow.js';

const form = (key) => SETTING_FORMS.find((f) => f.key === key);

test('queries', () => {
  assert.equal(userQuery({ q: 'budi', status: '', user_type: 'petani', role: '' }, 2, 20), '?page=2&limit=20&q=budi&user_type=petani');
  assert.deepEqual(filtersFromSearch('?role=admin&status=nope'), { q: '', status: '', user_type: '', role: 'admin' });
  assert.equal(auditQuery({ action: 'admin_view', actor_id: '' }, 1, 20), '?page=1&limit=20&action=admin_view');
});

test('userActions', () => {
  const me = { id: 1 };
  assert.deepEqual(userActions({ id: 2, role: 'user', status: 'active' }, me),
    { suspend: true, restore: false, reset: true, promote: true, demote: false });
  assert.deepEqual(userActions({ id: 2, role: 'user', status: 'suspended' }, me),
    { suspend: false, restore: true, reset: true, promote: false, demote: false });
  assert.deepEqual(userActions({ id: 2, role: 'admin', status: 'active' }, me),
    { suspend: true, restore: false, reset: false, promote: false, demote: true });
  assert.deepEqual(userActions({ id: 1, role: 'admin', status: 'active' }, me),
    { suspend: false, restore: false, reset: false, promote: false, demote: false });
  const p = userActions({ id: 3, role: 'user', status: 'pending' }, me);
  assert.equal(p.promote, false);
  assert.equal(p.suspend, true);
});

test('userRow', () => {
  const u = { id: 7, full_name: 'Budi', username: 'budi', user_type: 'petani', role: 'user', status: 'active',
    email: null, phone: '+6281234567890', last_login_at: null };
  assert.deepEqual(userRow(u).cells, ['Budi', 'budi', 'Petani', 'Pengguna', 'Aktif', '+6281234567890', 'Belum pernah', '']);
});

test('settingValue', () => {
  assert.deepEqual(settingValue(form('max_batch_files'), { value: '60' }), { error: 'Nilai harus antara 1 dan 50.', name: null });
  assert.deepEqual(settingValue(form('max_batch_files'), { value: '1,5' }), { error: 'Isi dengan bilangan bulat.', name: null });
  assert.deepEqual(settingValue(form('max_batch_files'), { value: ' 20 ' }), { value: 20 });
  assert.deepEqual(settingValue(form('otp'), { ttl_seconds: '30', resend_seconds: '60', max_sends_per_hour: '5' }),
    { error: 'Nilai harus antara 60 dan 900.', name: 'ttl_seconds' });
  const ok = settingValue(form('otp'), { ttl_seconds: '300', resend_seconds: '60', max_sends_per_hour: '5' });
  assert.deepEqual(ok, { value: { ttl_seconds: 300, resend_seconds: 60, max_sends_per_hour: 5 } });
  assert.deepEqual(settingValue(form('dashboard_alert_rules'), { damaged_pct_above: '12,5', damaged_pct_increase: '5' }),
    { value: { damaged_pct_above: 12.5, damaged_pct_increase: 5 } });
  const rules = form('dashboard_alert_rules');
  assert.equal(settingValue(rules, { damaged_pct_above: 'abc', damaged_pct_increase: '5' }).error, 'Isi dengan angka.');
  assert.equal(settingValue(rules, { damaged_pct_above: '', damaged_pct_increase: '5' }).error, 'Isi dengan angka.');
  assert.ok(READONLY_SETTINGS.every((k) => !SETTING_FORMS.some((f) => f.key === k)));
});

test('settingInputs', () => {
  assert.deepEqual(settingInputs(form('dashboard_alert_rules'), { damaged_pct_above: 12.5, damaged_pct_increase: 5 })[0], {
    id: 'set-dashboard_alert_rules-damaged_pct_above', name: 'damaged_pct_above',
    label: 'Peringatkan bila luas rusak di atas (%)', value: '12,5', min: 0, max: 100, step: '0.1' });
  assert.equal(settingInputs(form('max_upload_mb'), 30)[0].id, 'set-max_upload_mb-value');
});

test('audit rows', () => {
  const a = { id: 9, actor_id: 1, actor_username: 'admin1', action: 'status_change', entity: 'user', entity_id: 5,
    details: { from: 'active', to: 'suspended' }, ip: '127.0.0.1', created_at: '2026-12-09T02:00:00Z' };
  assert.deepEqual(auditRow(a).cells,
    ['09 Des 2026, 09.00 WIB', '@admin1', 'Status akun diubah', 'Pengguna #5', 'Aktif → Ditangguhkan', '127.0.0.1']);
  assert.equal(auditRow({ ...a, actor_id: null, actor_username: null }).cells[1], 'Sistem');
  assert.equal(auditRow({ ...a, action: 'x_y' }).cells[2], 'x_y');
  assert.equal(auditDetailText({ action: 'setting_change', details: { key: 'max_upload_mb', from: 30, to: 20 } }), 'max_upload_mb: 30 → 20');
});

test('reportSections', () => {
  const s = { users: { total: 4, admins: 1, by_status: { pending: 1, active: 2, suspended: 1 },
    by_type: { petani: 3, kelompok_tani: 0, mitra_industri: 1 } }, fields: 1,
  analyses: { by_status: { queued: 0, running: 0, completed: 2, completed_pct_only: 0, failed: 1 }, last_7_days: 2 }, delete_requests: 1 };
  const secs = reportSections(s);
  assert.deepEqual(secs.map((x) => x.title), ['Pengguna', 'Lahan', 'Analisis', 'Permintaan hapus akun']);
  assert.deepEqual(secs[0].rows.slice(0, 3), [{ label: 'Total pengguna', value: '4' }, { label: 'Admin', value: '1' },
    { label: 'Menunggu verifikasi', value: '1' }]);
  assert.equal(secs[0].rows.length, 8);
  assert.deepEqual(secs[2].rows.at(-1), { label: 'Diantrekan 7 hari terakhir', value: '2' });
  assert.deepEqual(secs[2].rows[0], { label: 'Menunggu antrean', value: '0' });
});

test('adminState', () => {
  assert.deepEqual(adminState(new ApiError(403, 'forbidden', 'x')), ADMIN_FORBIDDEN);
  assert.equal(adminState(new ApiError(404, 'not_found', 'x')).kind, 'missing');
});

test('audit rincian never shows contact data or codes', () => {
  const base = { id: 1, actor_id: 2, entity: 'user', entity_id: 3, ip: '::1', created_at: '2026-12-09T02:00:00Z' };
  for (const action of ['contact_change', 'admin_password_reset', 'register', 'password_reset', 'login_failed']) {
    const a = { ...base, action, details: { email: 'a@b.id', phone: '+628123456789', code: '123456', token: 'tok' } };
    const cell = auditRow(a).cells[4];
    assert.equal(cell, '–');
    assert.doesNotMatch(cell, /@|\+62|123456|tok/);
  }
});
