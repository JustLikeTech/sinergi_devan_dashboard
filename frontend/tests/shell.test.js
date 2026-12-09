import { test } from 'node:test';
import assert from 'node:assert/strict';
import { NAV_ITEMS, ADMIN_NAV_ITEMS, activeItem, navItemsFor, isAdminArea, crumbItems, modeMessage, initials } from '../public/js/shell.js';

test('NAV_ITEMS labels and hrefs', () => {
  assert.deepEqual(NAV_ITEMS.map((i) => i.label),
    ['Dasbor', 'Lahan & Petak', 'Unggah Foto Drone', 'Riwayat Analisis', 'Kelompok Tani', 'Profil & Pengaturan']);
  assert.ok(NAV_ITEMS.every((i) => i.href === `/app/${i.key}` && i.icon));
});

test('activeItem maps app paths to nav keys', () => {
  assert.equal(activeItem('/app/profil'), 'profil');
  assert.equal(activeItem('/app/lahan/12'), 'lahan');
  assert.equal(activeItem('/app/dasbor'), 'dasbor');
  assert.equal(activeItem('/app/nada'), null);
  assert.equal(activeItem('/app/lahanx'), null);
  assert.equal(activeItem('/auth/login'), null);
});

test('modeMessage', () => {
  assert.equal(modeMessage('amateur'), 'Mode Amatir aktif.');
  assert.equal(modeMessage('professional'), 'Mode Profesional aktif.');
});

test('initials never throws', () => {
  assert.equal(initials('Budi Santoso Putra'), 'BS');
  assert.equal(initials('  '), '?');
  assert.equal(initials(null), '?');
  assert.equal(initials(' sari'), 'S');
});

test('crumbItems puts Dasbor first once', async () => {
  const { crumbItems } = await import('../public/js/shell.js');
  assert.deepEqual(crumbItems([{ label: 'Lahan & Petak' }]).map((i) => i.label), ['Dasbor', 'Lahan & Petak']);
  assert.deepEqual(crumbItems([{ label: 'Dasbor' }]).map((i) => i.label), ['Dasbor']);
  assert.equal(crumbItems([])[0].href, '/app/dasbor');
});

test('admin nav', () => {
  assert.deepEqual(ADMIN_NAV_ITEMS.map((i) => i.label),
    ['Pengguna', 'Konten & Pengaturan', 'Laporan', 'Log Audit', 'Kembali ke Aplikasi']);
  assert.equal(activeItem('/admin/users/5'), 'users');
  assert.equal(activeItem('/admin/audit-log'), 'audit-log');
  assert.equal(activeItem('/adminx'), null);
  assert.equal(isAdminArea('/admin'), true);
  assert.equal(isAdminArea('/app/dasbor'), false);
});

test('navItemsFor', () => {
  assert.deepEqual(navItemsFor('/app/dasbor', 'admin').map((i) => i.key),
    ['dasbor', 'lahan', 'unggah', 'analisis', 'kelompok', 'admin', 'profil']);
  assert.deepEqual(navItemsFor('/app/dasbor', 'user'), NAV_ITEMS);
  assert.deepEqual(navItemsFor('/admin/users', 'admin'), ADMIN_NAV_ITEMS);
});

test('crumbItems', () => {
  assert.equal(crumbItems([{ label: 'Admin', href: '/admin/users' }, { label: 'Pengguna' }]).length, 2);
  assert.equal(crumbItems([{ label: 'Lahan & Petak' }])[0].label, 'Dasbor');
});
