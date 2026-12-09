// Account actions for the admin screens: every one is confirmed in a dialog (shared by the list and the detail page).
import { api } from '../lib/api.js';
import { h, openDialog, toast } from '../lib/ui.js';
import { userActions } from '../lib/admin-flow.js';
import { formatDateWib } from '../lib/format.js';
import { USER_STATUS_LABEL } from '../lib/labels.js';

const ACTIONS = (name) => ({
  suspend: { label: 'Tangguhkan', title: 'Tangguhkan akun?', confirm: 'Tangguhkan', kind: 'danger', patch: { status: 'suspended' },
    body: `${name.full} (@${name.user}) tidak dapat masuk sampai akun dipulihkan. Sesi yang sedang berjalan langsung berakhir.` },
  restore: { label: 'Pulihkan', title: 'Pulihkan akun?', confirm: 'Pulihkan', patch: { status: 'active' },
    body: `${name.full} dapat masuk lagi. Akun Mitra Industri yang nomor WhatsApp-nya belum terverifikasi kembali ke langkah verifikasi.` },
  promote: { label: 'Jadikan admin', title: `Jadikan ${name.full} admin?`, confirm: 'Jadikan Admin', patch: { role: 'admin' },
    body: `Admin dapat melihat semua pengguna serta lahan dan hasil analisis mereka (baca saja, tercatat di log audit), menangguhkan akun dan mengubah pengaturan sistem. ${name.full} perlu masuk lagi.` },
  demote: { label: 'Cabut akses admin', title: `Cabut akses admin ${name.full}?`, confirm: 'Cabut Akses', kind: 'danger', patch: { role: 'user' },
    body: `${name.full} kembali menjadi pengguna biasa dan perlu masuk lagi.` },
  reset: { label: 'Atur ulang kata sandi', title: 'Buat kode atur ulang?', confirm: 'Buat Kode',
    body: `Pastikan identitas ${name.full} sudah dicek langsung atau lewat telepon. Kode berlaku 24 jam dan hanya ditampilkan sekali.` },
});

function confirmDialog(spec, request, done) {
  let result;
  const run = async (ctx) => {
    ctx.setBusy(true);
    try {
      result = await request();
    } catch (err) {
      ctx.setBusy(false);
      ctx.setError(err);
      return;
    }
    ctx.setBusy(false);
    ctx.close();
  };
  openDialog({
    title: spec.title, body: h('p', {}, spec.body),
    actions: [{ label: 'Batal', kind: 'sec', autofocus: true, onClick: (c) => c.close() }, { label: spec.confirm, kind: spec.kind, onClick: run }],
    onClose: () => { if (result) done(result); }, // runs after the opener is gone, so the caller can move focus
  });
}

export function renderUserActions(container, user, me, { onChange }) {
  const allowed = userActions(user, me);
  const specs = ACTIONS({ full: user.full_name || user.username, user: user.username });
  const url = `/api/admin/users/${user.id}`;
  const buttons = Object.keys(specs).filter((k) => allowed[k]).map((k) => h('button', {
    type: 'button', class: 'btn sec',
    onclick: () => {
      const spec = specs[k];
      if (k === 'reset') {
        confirmDialog(spec, () => api(`${url}/password-reset`, { method: 'POST' }), (res) => codeDialog(user, res));
        return;
      }
      confirmDialog(spec, () => api(url, { method: 'PATCH', json: spec.patch }), (res) => {
        if (k === 'restore') toast(`Akun dipulihkan. Status: ${USER_STATUS_LABEL[res.status] ?? res.status}.`);
        onChange(res);
      });
    },
  }, specs[k].label));
  container.replaceChildren(...buttons);
}

// Last function on purpose: the only place the reset code is read (see test_reset_code_not_logged).
function codeDialog(user, res) {
  const digits = String(res.code);
  openDialog({
    title: `Kode atur ulang untuk ${user.full_name || user.username}`,
    body: h('div', {},
      h('p', { class: 'code-big', role: 'img', 'aria-label': digits.split('').join(' ') },
        h('span', {}, digits.slice(0, 3)), h('span', {}, digits.slice(3))),
      h('p', {}, `Berlaku sampai ${formatDateWib(res.expires_at)}.`),
      h('p', {}, 'Sampaikan kode ini sendiri kepada pengguna. Kode tidak akan ditampilkan lagi.')),
    actions: [{ label: 'Selesai', autofocus: true, onClick: (c) => c.close() }],
  });
}
