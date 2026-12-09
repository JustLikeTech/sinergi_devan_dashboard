import { ApiError, OFFLINE_MSG, SERVER_MSG } from './api.js';

export function stateForError(err) {
  if (err instanceof ApiError) {
    if (err.status === 403) return { kind: 'forbidden', title: 'Akses ditolak', body: 'Data ini milik pengguna lain.' };
    if (err.status === 404) return { kind: 'missing', title: 'Data tidak ditemukan', body: 'Data mungkin sudah dihapus.' };
    if (err.code === 'offline') return { kind: 'offline', title: 'Tidak ada koneksi', body: OFFLINE_MSG };
    return { kind: 'error', title: 'Data tidak dapat dimuat', body: err.detail };
  }
  return { kind: 'error', title: 'Data tidak dapat dimuat', body: SERVER_MSG };
}

export const canEdit = (record, me) => (record.user_id ?? record.owner_id ?? record.requested_by) === me.id;
