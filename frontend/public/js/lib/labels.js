// Indonesian labels for API codes; the only place they live.
export const STATUS_LABEL = {
  queued: 'Menunggu antrean', running: 'Sedang diproses', completed: 'Selesai',
  completed_pct_only: 'Selesai (hanya persen)', failed: 'Gagal',
};
export const SOURCE_LABEL = {
  synthetic_pix2pix: 'NDVI sintetis (Pix2Pix)',
  synthetic_cyclegan: 'NDVI sintetis (CycleGAN, pembanding)',
  real_multispectral: 'NDVI asli (multispektral)',
};
export const AREA_SOURCE_LABEL = {
  geotiff_crs: 'Dihitung dari koordinat GeoTIFF', exif_estimated: 'Perkiraan dari metadata foto drone',
  field_polygon: 'Dihitung dari batas lahan', manual: 'Luas yang Anda isi', none: 'Luas tidak tersedia',
};
export const PHASE_LABEL = { vegetative: 'Vegetatif', generative: 'Generatif', ripening: 'Pematangan', other: 'Lainnya' };
export const FLAG_LABEL = { no_gps: 'Tanpa GPS', not_nadir: 'Kamera tidak tegak lurus (lebih landai dari -85°)' };
export const METADATA_LABEL = { complete: 'Lengkap', partial: 'Sebagian', stripped: 'Metadata hilang' };
export const GROUP_ROLE_LABEL = { leader: 'Ketua', member: 'Anggota' };
export const STAGES = ['Unggah', 'Validasi metadata', 'Inferensi Pix2Pix', 'Klasifikasi NDVI', 'Hitung luas'];
export const HEALTHY = ['sangat_sehat', 'sehat']; // mirrors services/insight.pct_sehat; the only class codes in JS (R85)
export const damagedCodes = (healthClasses) => healthClasses.classes.filter((c) => c.is_damaged).map((c) => c.code);
export const USER_STATUS_LABEL = { pending: 'Menunggu verifikasi', active: 'Aktif', suspended: 'Ditangguhkan' };
export const USER_TYPE_LABEL = { petani: 'Petani', kelompok_tani: 'Kelompok Tani', mitra_industri: 'Mitra Industri' };
export const ROLE_LABEL = { user: 'Pengguna', admin: 'Admin' };
export const AUDIT_ACTION_LABEL = {
  account_anonymised: 'Akun dianonimkan', account_locked: 'Akun terkunci', admin_password_reset: 'Kode atur ulang oleh admin', admin_view: 'Admin melihat data',
  contact_change: 'Kontak diubah', delete_request: 'Permintaan hapus akun', field_delete: 'Lahan dihapus',
  field_split: 'Lahan dibelah', group_create: 'Kelompok dibuat', group_member_add: 'Anggota kelompok ditambah',
  group_member_remove: 'Anggota kelompok dikeluarkan', group_dissolve: 'Kelompok dibubarkan', login_failed: 'Gagal masuk', password_change: 'Kata sandi diubah',
  password_reset: 'Kata sandi diatur ulang', register: 'Pendaftaran', role_change: 'Akses sistem diubah',
  scheme_change: 'Skema kelas diaktifkan', setting_change: 'Pengaturan diubah', status_change: 'Status akun diubah',
  user_type_change: 'Peran profil diubah',
};
export const ENTITY_LABEL = { user: 'Pengguna', field: 'Lahan', ndvi_analysis: 'Analisis', image: 'Foto',
  orthomosaic: 'Ortomosaik', upload_batch: 'Batch unggah', farmer_group: 'Kelompok tani', app_setting: 'Pengaturan',
  health_class_scheme: 'Skema kelas' };
