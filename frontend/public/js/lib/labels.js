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
