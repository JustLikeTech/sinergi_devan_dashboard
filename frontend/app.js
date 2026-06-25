/**
 * app.js — Logika Utama Dashboard Peta Sawah
 * Menggunakan Leaflet.js + OpenStreetMap (open-source)
 */

// ---- Hitung luas area dari koordinat (Haversine / Spherical Excess) ----
function calcAreaHa(coords) {
  const R = 6371000; // radius bumi dalam meter
  let area = 0;
  const n = coords.length;
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n;
    const lat1 = coords[i][0] * Math.PI / 180;
    const lat2 = coords[j][0] * Math.PI / 180;
    const dLng = (coords[j][1] - coords[i][1]) * Math.PI / 180;
    area += dLng * (2 + Math.sin(lat1) + Math.sin(lat2));
  }
  area = Math.abs(area * R * R / 2) / 10000; // konversi m² → hektar
  return area;
}

// ---- NDVI → klasifikasi kesehatan (sesuai system brief) ----
function deriveHealth(ndvi) {
  if (ndvi >= 0.66) return 'very_healthy';
  if (ndvi >= 0.33) return 'healthy';
  if (ndvi >= 0)    return 'less_healthy';
  return 'broken';
}

// ---- Label maps (Bahasa Indonesia) ----
var HEALTH_LABEL = {
  very_healthy: 'Sangat Sehat',
  healthy:      'Sehat',
  less_healthy: 'Kurang Sehat',
  broken:       'Rusak'
};
var CAUSE_LABEL = {
  flood:                  'Banjir',
  drought:                'Kekeringan',
  pest:                   'Hama',
  fertilizer_deficiency:  'Kurang Pupuk',
  water_stress:           'Kekurangan Air',
  disease:                'Penyakit'
};
var CAUSE_KEYS = ['flood','drought','pest','fertilizer_deficiency','water_stress','disease'];
var CROP_LABEL = { rice: 'Padi', edamame: 'Edamame' };

// ---- Rice varieties & growth phases ----
var RICE_VARIETIES = [
  'Ciherang','Mekongga','IR64','IR42','Inpari 32','Inpari 33','Inpari 42',
  'Inpari 43','Inpari Sidenuk','Memberamo','Conde','Pandanwangi','Rojolele',
  'Logawa','Ciliwung','Fatmawati','Cigeulis','Sintanur','Silugonggo','Situbagendit'
];
var RICE_PHASES = [
  { value: 'persemaian',      label: 'Persemaian (0–14 HST)' },
  { value: 'vegetatif_awal',  label: 'Vegetatif Awal (14–35 HST)' },
  { value: 'vegetatif_akhir', label: 'Vegetatif Akhir (35–65 HST)' },
  { value: 'reproduktif',     label: 'Reproduktif / Inisiasi Malai (65–80 HST)' },
  { value: 'pengisian',       label: 'Pengisian Bulir (80–105 HST)' },
  { value: 'pematangan',      label: 'Pematangan (105–120 HST)' },
  { value: 'growing',         label: 'Pertumbuhan (umum)' },
  { value: 'ready',           label: 'Siap Panen' },
  { value: 'harvest',         label: 'Panen' },
];

// ---- API config ----
// Gebruik een andere naam dan API_BASE (die al const is in auth.js)
var FIELDS_API_BASE = (typeof API_BASE !== 'undefined') ? API_BASE : 'http://localhost:8000';

// ---- FIELDS array (populated from API or fallback) ----
// Sebelumnya dari fields.js, sekarang dari API.
// Tetap global supaya semua fungsi existing yang baca FIELDS.xxx masih jalan.
var FIELDS = [];

// ---- IMAGES array + markers (populated from API) ----
var IMAGES = [];
var imageMarkers = {};  // id → L.marker
var fieldImageOverlays = {};  // field_id → L.imageOverlay RGB (permanent)
var fieldNdviOverlays  = {};  // field_id → L.imageOverlay NDVI colormap
var fieldsWithImages = {};    // field_id → true (for transparent polygon check)

// ---- Map API response (snake_case) ke JS format (camelCase) ----
function apiFieldToJS(f) {
  return {
    id:              f.id,
    user_id:         f.user_id,
    name:            f.name,
    color:           f.color,
    farmer:          f.farmer,
    cropType:        f.crop_type,
    variety:         f.variety,
    status:          f.status,
    location:        f.location,
    provinsi:        f.provinsi,
    kabupaten:       f.kabupaten,
    kecamatan:       f.kecamatan,
    specialNote:     f.special_note,
    planted:         f.planted,
    harvest:         f.harvest,
    yieldPerHa:      f.yield_per_ha,
    avgNDVI:         f.avg_ndvi,
    damagePercent:   f.damage_percent,
    lastMonitoring:  f.last_monitoring,
    damageCauses:    f.damage_causes || [],
    coords:          f.coords || [],
    weather:         f.weather || null,
    // Computed fields dari API
    areaHa:          f.area_ha,
    totalYield:      f.total_yield,
    healthCategory:  f.health_category
  };
}

// ---- Load fields: API → fallback ke fields.js jika server mati ----
function loadFieldsFromAPI() {
  var token = getToken(); // dari auth.js
  if (!token) return Promise.reject('no token');

  return fetch(FIELDS_API_BASE + '/api/fields', {
    headers: { 'Authorization': 'Bearer ' + token }
  })
  .then(function(res) {
    if (!res.ok) throw new Error('API error: ' + res.status);
    return res.json();
  })
  .then(function(data) {
    return data.map(apiFieldToJS);
  });
}

function renderAllFields() {
  // Bersihkan peta dan sidebar dari field lama
  Object.keys(polygons).forEach(function(id) {
    map.removeLayer(polygons[id]);
    delete polygons[id];
  });
  var listEl = document.getElementById('field-list');
  if (listEl) listEl.innerHTML = '';
  activeId = null;
  document.getElementById('popup-panel').style.display = 'none';

  // Render setiap field ke peta + sidebar
  FIELDS.forEach(function(field) {
    addFieldToMapAndSidebar(field);
  });

  updateHeaderStats();
  rebuildFieldJump();
  setLayer(currentLayer);
}

function initApp() {
  loadFieldsFromAPI()
    .then(function(fields) {
      FIELDS = fields;
      console.log('[initApp] Loaded', FIELDS.length, 'fields from API');
      renderAllFields();
      // Setelah fields ter-render, load images
      return loadImagesFromAPI();
    })
    .then(function(images) {
      IMAGES = images;
      console.log('[initApp] Loaded', IMAGES.length, 'images from API');
      renderImageMarkers();
      renderFieldImageOverlays();
    })
    .catch(function(err) {
      console.warn('[initApp] API fetch failed:', err);
      // Fallback: gunakan FIELDS dari fields.js jika tersedia
      if (typeof window.FIELDS_FALLBACK !== 'undefined') {
        FIELDS = window.FIELDS_FALLBACK;
        // Compute area/yield/health untuk fallback data
        FIELDS.forEach(function(f) {
          f.areaHa         = calcAreaHa(f.coords);
          f.totalYield     = f.areaHa * f.yieldPerHa;
          f.healthCategory = deriveHealth(f.avgNDVI);
        });
        console.log('[initApp] Using fallback data:', FIELDS.length, 'fields');
        renderAllFields();
      } else {
        console.log('[initApp] No fallback data. Dashboard kosong.');
        updateHeaderStats();
        rebuildFieldJump();
        setLayer('rgb');
      }
    });
}

// ---- Init Leaflet Map (OpenStreetMap tiles) ----
// ---- Init Leaflet Map with dual basemaps ----
var map = L.map('map', {
  zoomControl: true,
  attributionControl: true
}).setView([-7.258, 112.713], 14);

// Basemap: ESRI Satellite (satu-satunya basemap aktif untuk saat ini)
var satelliteLayer = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
  attribution: '© Esri, Maxar, Earthstar Geographics',
  maxZoom: 19
});

// Basemap registry
var BASEMAPS = {
  satellite: { layer: satelliteLayer, label: 'Satelit' },
};

// Default: satellite view
var currentBasemap = 'satellite';
satelliteLayer.addTo(map);

// Switch basemap
function setBasemap(key) {
  if (!BASEMAPS[key] || key === currentBasemap) return;
  var current = BASEMAPS[currentBasemap];
  if (current) map.removeLayer(current.layer);
  BASEMAPS[key].layer.addTo(map);
  currentBasemap = key;
  document.querySelectorAll('.basemap-opt').forEach(function(el) {
    el.classList.toggle('active', el.dataset.key === key);
  });
}

// Suppress click propagation on basemap picker
var basemapPicker = document.getElementById('basemap-picker');
if (basemapPicker) {
  L.DomEvent.disableClickPropagation(basemapPicker);
  L.DomEvent.disableScrollPropagation(basemapPicker);
}

// Cegah klik pada draw-bar (tombol 4 Sudut / Bebas / Selesai / Batal)
// merambat ke peta dan menambahkan titik gambar.
var drawBarEl = document.getElementById('draw-bar');
if (drawBarEl) {
  L.DomEvent.disableClickPropagation(drawBarEl);
  L.DomEvent.disableScrollPropagation(drawBarEl);
}

// ---- State ----
var polygons = {};
var activeId   = null;
var editingFieldId = null;  // id petak yang sedang diedit (null = mode buat baru)
var currentLayer = 'rgb'; // 'rgb' | 'ndvi' | 'classified'

// Suppress click/scroll bubbling on the new layer-toggle and legend elements
// (same fix as the draw-bar: they sit inside #map and would otherwise
// register as map clicks).
['layer-toggle', 'legend'].forEach(function(id) {
  const el = document.getElementById(id);
  if (el) {
    L.DomEvent.disableClickPropagation(el);
    L.DomEvent.disableScrollPropagation(el);
  }
});

// ---- Color helpers ----
// Continuous NDVI ramp: red (damaged) → orange → yellow → light green → dark green
// Stops match the legend gradient stops.
function ndviToColor(v) {
  if (v < 0)    return '#A32D2D'; // broken
  if (v < 0.25) return '#D85A30'; // very poor
  if (v < 0.50) return '#EF9F27'; // poor / less healthy
  if (v < 0.75) return '#97C459'; // healthy
  return '#1D9E75';               // very healthy
}

// Discrete classified colors (sesuai 4 kategori system brief)
var HEALTH_COLOR = {
  very_healthy: '#1D9E75',
  healthy:      '#97C459',
  less_healthy: '#EF9F27',
  broken:       '#E24B4A'
};

// Sedikit gelapkan warna untuk stroke (multiply ~0.7 secara visual)
function darken(hex) {
  const h = hex.replace('#','');
  const r = parseInt(h.substring(0,2), 16);
  const g = parseInt(h.substring(2,4), 16);
  const b = parseInt(h.substring(4,6), 16);
  const f = 0.7;
  const dr = Math.round(r * f), dg = Math.round(g * f), db = Math.round(b * f);
  return '#' + [dr,dg,db].map(function(n){
    const s = n.toString(16);
    return s.length === 1 ? '0' + s : s;
  }).join('');
}

// ---- Polygon styles (layer-aware) ----
function getStyle(field, active) {
  // Jika field punya image overlay, polygon hanya outline (tidak ada fill)
  var hasImage = fieldsWithImages[field.id];

  let fill, stroke;
  if (currentLayer === 'ndvi') {
    fill   = ndviToColor(field.avgNDVI);
    stroke = darken(fill);
  } else {
    // 'rgb': pakai warna pilihan user
    fill   = field.color;
    stroke = field.color;
  }

  var hasNdviOverlay = !!fieldNdviOverlays[field.id];
  // Jika ada image overlay yang aktif → polygon hanya outline tipis
  if (hasImage && currentLayer === 'rgb') {
    return {
      color:       'rgba(255,255,255,0.4)',
      weight:      active ? 2 : 0.5,
      opacity:     0.6,
      fillColor:   'transparent',
      fillOpacity: 0,
      dashArray:   active ? null : '2 4'
    };
  }
  if (hasNdviOverlay && currentLayer === 'ndvi') {
    return {
      color:       'rgba(255,255,255,0.4)',
      weight:      active ? 2 : 0.5,
      opacity:     0.6,
      fillColor:   'transparent',
      fillOpacity: 0,
      dashArray:   active ? null : '2 4'
    };
  }

  return {
    color:       stroke,
    weight:      active ? 2.5 : 1.5,
    opacity:     1,
    fillColor:   fill,
    fillOpacity: active ? 0.55 : 0.28
  };
}

// ---- Label map status → Bahasa Indonesia ----
var STATUS_LABEL = {
  ready:           'Siap Panen',
  growing:         'Pertumbuhan',
  harvest:         'Panen',
  persemaian:      'Persemaian',
  vegetatif_awal:  'Vegetatif Awal',
  vegetatif_akhir: 'Vegetatif Akhir',
  reproduktif:     'Reproduktif',
  pengisian:       'Pengisian Bulir',
  pematangan:      'Pematangan',
};

// ---- Helper: HTML innerHTML untuk satu sidebar item ----
function buildFieldItemHTML(field) {
  const statusClass = (field.status === 'ready' || field.status === 'pematangan')
    ? 'status-ready'
    : field.status === 'harvest'
      ? 'status-harvest'
      : 'status-growing';
  const shortName = field.name.replace('Petak ', '');
  const health    = field.healthCategory || 'healthy';

  return '' +
    '<div class="field-name">' +
      '<span class="field-dot" style="background:' + field.color + '"></span>' +
      '<span class="health-dot health-' + health + '" title="' + (HEALTH_LABEL[health] || '') + '"></span>' +
      shortName +
    '</div>' +
    '<div class="field-meta">' +
      '<span>' + field.areaHa.toFixed(2) + ' ha</span>' +
      '<span>NDVI ' + field.avgNDVI.toFixed(2) + '</span>' +
    '</div>' +
    '<span class="field-status ' + statusClass + '">' + STATUS_LABEL[field.status] + '</span>';
}

// ---- Aktifkan & tampilkan detail satu field (Wireframe Desain 2) ----
function activateField(id) {
  if (activeId !== null && polygons[activeId]) {
    const prev = FIELDS.find(function(f) { return f.id === activeId; });
    polygons[activeId].setStyle(getStyle(prev, false));
  }
  document.querySelectorAll('.field-item').forEach(function(el) {
    el.classList.remove('active');
  });

  activeId = id;
  const field = FIELDS.find(function(f) { return f.id === id; });
  polygons[id].setStyle(getStyle(field, true));

  const listItem = document.querySelector('.field-item[data-id="' + id + '"]');
  if (listItem) listItem.classList.add('active');

  // ---- Tampilkan popup-panel ----
  document.getElementById('popup-panel').style.display = 'block';
  document.getElementById('detail-name').textContent = field.name;

  // Info read-only
  var areaM2 = field.areaHa * 10000;
  document.getElementById('d-area').textContent =
    areaM2.toFixed(0) + ' m² (' + field.areaHa.toFixed(3) + ' ha)';
  document.getElementById('d-farmer').textContent  = field.farmer || '–';

  // Lokasi: gabungkan jadi satu baris ringkas
  var locParts = [field.location, field.kecamatan, field.kabupaten, field.provinsi]
    .filter(function(x) { return x; });
  document.getElementById('d-location').textContent = locParts.length
    ? locParts.join(', ')
    : '–';

  // NDVI & health
  document.getElementById('d-ndvi').textContent = field.avgNDVI != null
    ? field.avgNDVI.toFixed(2) : '–';
  var healthEl = document.getElementById('d-health');
  healthEl.textContent = HEALTH_LABEL[field.healthCategory] || '–';
  healthEl.className   = 'health-badge health-' + (field.healthCategory || 'healthy');

  // Yield
  document.getElementById('d-yield').textContent = field.yieldPerHa != null
    ? field.yieldPerHa + ' ton/ha' : '–';

  // NDVI Classification — selalu tampil, isi dengan data jika tersedia
  var fieldImg = IMAGES.find(function(im) { return im.fieldId === id && im.ndviClasses; });
  if (fieldImg && fieldImg.ndviClasses) {
    var nc = fieldImg.ndviClasses;
    document.getElementById('nc-non-veg').textContent  = nc.non_veg  != null ? nc.non_veg.toFixed(2)  + '%' : '–';
    document.getElementById('nc-sparse').textContent   = nc.sparse   != null ? nc.sparse.toFixed(2)   + '%' : '–';
    document.getElementById('nc-moderate').textContent = nc.moderate != null ? nc.moderate.toFixed(2) + '%' : '–';
    document.getElementById('nc-dense').textContent    = nc.dense    != null ? nc.dense.toFixed(2)    + '%' : '–';
  } else {
    ['nc-non-veg','nc-sparse','nc-moderate','nc-dense'].forEach(function(elId) {
      document.getElementById(elId).textContent = '–';
    });
  }

  // Form Detail Lahan — mulai dalam keadaan tertutup setiap kali panel diaktifkan
  var formWrap = document.getElementById('pp-form-wrap');
  var toggleBtn = document.getElementById('btn-toggle-form');
  if (formWrap) formWrap.style.display = 'none';
  if (toggleBtn) toggleBtn.classList.remove('open');

  // ---- Pre-fill form Wireframe 2 ----
  populatePPDropdowns();

  var ppVariety = document.getElementById('pp-variety');
  if (ppVariety) {
    ppVariety.value = field.variety || '';
    // Jika variety tidak ada di dropdown, tambahkan sementara
    if (field.variety && !ppVariety.querySelector('option[value="' + field.variety + '"]')) {
      var opt = document.createElement('option');
      opt.value = opt.textContent = field.variety;
      ppVariety.appendChild(opt);
      ppVariety.value = field.variety;
    }
  }
  var ppPlanted = document.getElementById('pp-planted');
  if (ppPlanted) ppPlanted.value = parseDateID(field.planted) || '';

  var ppHarvest = document.getElementById('pp-harvest');
  if (ppHarvest) ppHarvest.value = parseDateID(field.harvest) || '';

  var ppStatus = document.getElementById('pp-status');
  if (ppStatus) ppStatus.value = field.status || '';

  var ppNote = document.getElementById('pp-note');
  if (ppNote) ppNote.value = field.specialNote || '';
}

// ---- Toggle form Detail Lahan ----
function toggleDetailForm() {
  var formWrap = document.getElementById('pp-form-wrap');
  var toggleBtn = document.getElementById('btn-toggle-form');
  if (!formWrap) return;
  var open = formWrap.style.display !== 'none';
  formWrap.style.display = open ? 'none' : 'block';
  if (toggleBtn) toggleBtn.classList.toggle('open', !open);
}

// ---- Populasi dropdown varietasi & fase di Wireframe 2 ----
var _ppDropdownsBuilt = false;
function populatePPDropdowns() {
  if (_ppDropdownsBuilt) return;
  _ppDropdownsBuilt = true;

  // Variety dropdown
  var sel = document.getElementById('pp-variety');
  if (sel && sel.options.length <= 1) {
    RICE_VARIETIES.forEach(function(v) {
      var opt = document.createElement('option');
      opt.value = opt.textContent = v;
      sel.appendChild(opt);
    });
  }

  // Datalist in main modal
  var dl = document.getElementById('f-variety-list');
  if (dl) {
    RICE_VARIETIES.forEach(function(v) {
      var opt = document.createElement('option');
      opt.value = v;
      dl.appendChild(opt);
    });
  }

  // Status / fase dropdown in Wireframe 2
  var stSel = document.getElementById('pp-status');
  if (stSel && stSel.options.length <= 1) {
    RICE_PHASES.forEach(function(p) {
      var opt = document.createElement('option');
      opt.value = p.value;
      opt.textContent = p.label;
      stSel.appendChild(opt);
    });
  }

  // Status dropdown in main modal — expand with rice phases
  var fStatus = document.getElementById('f-status');
  if (fStatus) {
    fStatus.innerHTML = '';
    RICE_PHASES.forEach(function(p) {
      var opt = document.createElement('option');
      opt.value = p.value;
      opt.textContent = p.label;
      fStatus.appendChild(opt);
    });
  }
}

// ---- Simpan detail Wireframe 2 via PUT ----
function saveFieldDetails() {
  if (activeId === null) return;
  var token = getToken();
  if (!token) { showToast('Sesi habis, silakan login ulang'); return; }

  var variety  = (document.getElementById('pp-variety').value || '').trim();
  var planted  = document.getElementById('pp-planted').value;
  var harvest  = document.getElementById('pp-harvest').value;
  var status   = document.getElementById('pp-status').value || 'growing';
  var note     = (document.getElementById('pp-note').value || '').trim();

  var saveBtn = document.getElementById('pp-save');
  if (saveBtn) saveBtn.disabled = true;

  var body = {
    variety:      variety || null,
    planted:      planted  ? formatDateID(planted)  : null,
    harvest:      harvest  ? formatDateID(harvest)  : null,
    status:       status,
    special_note: note || null,
  };

  fetch(FIELDS_API_BASE + '/api/fields/' + activeId, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token },
    body: JSON.stringify(body)
  })
  .then(function(res) {
    if (!res.ok) return res.json().then(function(d) { throw new Error(d.detail || 'Gagal menyimpan'); });
    return res.json();
  })
  .then(function(data) {
    var field = apiFieldToJS(data);
    var idx = FIELDS.findIndex(function(f) { return f.id === activeId; });
    if (idx >= 0) FIELDS[idx] = field;

    var poly = polygons[activeId];
    if (poly) {
      poly.setStyle(getStyle(field, true));
      poly.setPopupContent(makePopupHTML(field));
    }
    var item = document.querySelector('.field-item[data-id="' + activeId + '"]');
    if (item) item.innerHTML = buildFieldItemHTML(field);

    updateHeaderStats();
    rebuildFieldJump();
    renderImageMarkers();

    // Tutup form setelah simpan — user bisa buka lagi via tombol "Detail Lahan"
    var formWrap = document.getElementById('pp-form-wrap');
    var toggleBtn = document.getElementById('btn-toggle-form');
    if (formWrap) formWrap.style.display = 'none';
    if (toggleBtn) toggleBtn.classList.remove('open');

    showToast('Detail petak "' + field.name + '" disimpan');
  })
  .catch(function(err) {
    showToast('Error: ' + err.message);
  })
  .finally(function() {
    if (saveBtn) saveBtn.disabled = false;
  });
}

// ---- Buat popup HTML ----
function makePopupHTML(field) {
  const healthLabel = HEALTH_LABEL[field.healthCategory] || '–';
  const healthCls   = 'health-badge health-' + field.healthCategory;
  return '<div style="min-width:190px">' +
    '<div style="font-weight:600;font-size:13px;margin-bottom:8px;color:#111">' + field.name + '</div>' +
    '<table style="width:100%;font-size:12px;border-collapse:collapse">' +
    '<tr><td style="color:#888;padding:2px 0">Luas</td><td style="text-align:right;font-weight:500;color:#111">' + field.areaHa.toFixed(2) + ' ha</td></tr>' +
    '<tr><td style="color:#888;padding:2px 0">Tanaman</td><td style="text-align:right;font-weight:500;color:#111">' + (CROP_LABEL[field.cropType] || field.cropType) + '</td></tr>' +
    '<tr><td style="color:#888;padding:2px 0">Varietas</td><td style="text-align:right;font-weight:500;color:#111">' + field.variety + '</td></tr>' +
    '<tr><td style="color:#888;padding:2px 0">NDVI</td><td style="text-align:right;font-weight:500;color:#111">' + field.avgNDVI.toFixed(2) + '</td></tr>' +
    '<tr><td style="color:#888;padding:2px 0">Klasifikasi</td><td style="text-align:right"><span class="' + healthCls + '">' + healthLabel + '</span></td></tr>' +
    '<tr><td style="color:#888;padding:2px 0">Kerusakan</td><td style="text-align:right;font-weight:500;color:#111">' + field.damagePercent + ' %</td></tr>' +
    '<tr><td style="color:#888;padding:2px 0">Est. Panen</td><td style="text-align:right;font-weight:500;color:#1D9E75">' + field.totalYield.toFixed(1) + ' ton</td></tr>' +
    '</table>' +
    '</div>';
}

// ---- Build sidebar list & polygon untuk setiap field ----
var fieldListEl = document.getElementById('field-list');

// FIELDS.forEach untuk membuat polygon + sidebar item
// sudah dipindahkan ke renderAllFields() → dipanggil dari initApp()


/* =====================================================================
   STAGE 1.1 — Bug fixes only (no new features)
   Implementasi fungsi yang sudah dipanggil dari HTML tetapi belum ada.
   ===================================================================== */

// ---- Toast notification ----
var toastTimer = null;
function showToast(msg) {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = msg;
  el.style.display = 'block';
  clearTimeout(toastTimer);
  toastTimer = setTimeout(function() {
    el.style.display = 'none';
  }, 2200);
}

// ---- Header stats ----
function updateHeaderStats() {
  let totalArea = 0;
  let totalYield = 0;
  FIELDS.forEach(function(f) {
    totalArea += f.areaHa;
    totalYield += f.totalYield;
  });
  const elArea  = document.getElementById('stat-total-lahan');
  const elYield = document.getElementById('stat-total-panen');
  const elCount = document.getElementById('stat-total-petak');
  if (elArea)  elArea.textContent  = totalArea.toFixed(1) + ' ha';
  if (elYield) elYield.textContent = totalYield.toFixed(1) + ' ton';
  if (elCount) elCount.textContent = FIELDS.length;
}
// updateHeaderStats dan rebuildFieldJump dipanggil dari renderAllFields() via initApp()

// ---- Field jump selector (navigasi cepat antar petak) ----
function rebuildFieldJump() {
  const sel = document.getElementById('field-jump');
  if (!sel) return;

  // urutkan field berdasarkan nama (A → Z)
  const sorted = FIELDS.slice().sort(function(a, b) {
    return a.name.localeCompare(b.name, 'id');
  });

  if (sorted.length === 0) {
    sel.innerHTML = '<option value="">Belum ada petak</option>';
    sel.disabled = true;
    return;
  }

  sel.disabled = false;
  let html = '<option value="">Pilih Petak…</option>';
  sorted.forEach(function(f) {
    const shortName = f.name.replace('Petak ', '');
    html += '<option value="' + f.id + '">' +
      shortName + '  ·  ' + f.areaHa.toFixed(2) + ' ha' +
    '</option>';
  });
  sel.innerHTML = html;
}
// rebuildFieldJump dipanggil dari renderAllFields() via initApp()

function jumpToField(idStr) {
  if (!idStr) return; // user memilih placeholder
  const id = parseInt(idStr, 10);
  const field = FIELDS.find(function(f) { return f.id === id; });
  const poly  = polygons[id];
  if (!field || !poly) return;

  activateField(id);
  // flyToBounds memberi animasi smooth saat berpindah ke lokasi jauh
  map.flyToBounds(poly.getBounds(), { padding: [40, 40], duration: 0.8 });
  poly.openPopup();

  // reset selector kembali ke placeholder agar bisa dipakai ulang
  const sel = document.getElementById('field-jump');
  if (sel) sel.value = '';
}

// ---- Layer toggle (RGB / NDVI / Klasifikasi) ----
function setLayer(layer) {
  if (layer !== 'rgb' && layer !== 'ndvi') return;
  currentLayer = layer;

  // update tombol toggle (active state)
  document.querySelectorAll('#layer-toggle button').forEach(function(btn) {
    btn.classList.toggle('active', btn.dataset.layer === layer);
  });

  // Tampilkan/sembunyikan image overlays sesuai layer
  Object.keys(fieldImageOverlays).forEach(function(id) {
    fieldImageOverlays[id].setOpacity(layer === 'rgb' ? 0.92 : 0);
  });
  Object.keys(fieldNdviOverlays).forEach(function(id) {
    fieldNdviOverlays[id].setOpacity(layer === 'ndvi' ? 0.88 : 0);
  });

  // repaint semua polygon dengan style baru
  FIELDS.forEach(function(f) {
    const poly = polygons[f.id];
    if (poly) poly.setStyle(getStyle(f, f.id === activeId));
  });

  // update legend
  rebuildLegend();
}

function rebuildLegend() {
  const wrap  = document.getElementById('legend');
  const title = document.getElementById('legend-title');
  const body  = document.getElementById('legend-body');
  if (!wrap || !title || !body) return;

  if (currentLayer === 'rgb') {
    wrap.classList.remove('visible');
    body.innerHTML = '';
    return;
  }

  wrap.classList.add('visible');

  if (currentLayer === 'ndvi') {
    title.textContent = 'Indeks NDVI';
    body.innerHTML =
      '<div class="legend-gradient"></div>' +
      '<div class="legend-gradient-labels">' +
        '<span>-1.0</span>' +
        '<span>0.0</span>' +
        '<span>1.0</span>' +
      '</div>';
  }
}

// ---- Color (fixed default — color picker removed per new design) ----
var selectedColor = '#1D9E75';
function buildColorPicker() { /* color picker removed */ }

// ---- Damage cause picker (checkboxes di modal) ----
function buildCausePicker() {
  const wrap = document.getElementById('cause-picker');
  if (!wrap) return;
  wrap.innerHTML = '';
  CAUSE_KEYS.forEach(function(k) {
    const lbl = document.createElement('label');
    lbl.className = 'cause-opt';
    lbl.innerHTML =
      '<input type="checkbox" value="' + k + '" />' +
      '<span>' + CAUSE_LABEL[k] + '</span>';
    const cb = lbl.querySelector('input');
    cb.addEventListener('change', function() {
      lbl.classList.toggle('checked', cb.checked);
    });
    wrap.appendChild(lbl);
  });
}

function getSelectedCauses() {
  const wrap = document.getElementById('cause-picker');
  if (!wrap) return [];
  const out = [];
  wrap.querySelectorAll('input[type="checkbox"]').forEach(function(cb) {
    if (cb.checked) out.push(cb.value);
  });
  return out;
}

// ---- Drawing state ----
var drawing = false;
var drawMode = 'corner4';     // 'corner4' (default) | 'free'
var drawClicks = [];          // [[lat,lng], ...]  4 for corner4, N (≥3) for free
var drawMarkers = [];         // L.marker untuk setiap titik
var drawPreview = null;       // L.polygon preview saat ada >=3 titik

function setDrawBarText(t) {
  const el = document.getElementById('draw-bar-text');
  if (el) el.textContent = t;
}

// ---- Mode toggle ----
function setDrawMode(mode) {
  if (mode !== 'corner4' && mode !== 'free') return;
  drawMode = mode;

  // update toggle buttons
  document.querySelectorAll('#draw-mode-toggle button').forEach(function(btn) {
    btn.classList.toggle('active', btn.dataset.mode === mode);
  });

  updateDrawBarUI();
}

// Refresh draw-bar text + finish button visibility berdasarkan state saat ini
function updateDrawBarUI() {
  const n = drawClicks.length;
  const finishBtn = document.getElementById('btn-finish-draw');

  if (drawMode === 'corner4') {
    // Mode 4 sudut
    if (finishBtn) finishBtn.classList.remove('visible');
    if (n < 4) {
      setDrawBarText('Klik titik ' + (n + 1) + ' dari 4 sudut sawah');
    } else {
      setDrawBarText('4 titik selesai — silakan isi data petak');
    }
  } else {
    // Mode bebas
    if (n === 0) {
      setDrawBarText('Klik titik untuk mulai (bebas, minimal 3 titik)');
    } else if (n < 3) {
      setDrawBarText('Titik ke-' + n + ' · butuh minimal 3 titik');
    } else {
      setDrawBarText('Titik ke-' + n + ' · klik tombol "Selesai" untuk simpan');
    }
    // tombol selesai hanya muncul saat ≥3 titik
    if (finishBtn) finishBtn.classList.toggle('visible', n >= 3);
  }
}

function startDrawing() {
  if (drawing) return;
  drawing = true;
  drawClicks = [];
  drawMarkers = [];
  drawPreview = null;
  drawMode = 'corner4'; // default tiap kali mulai menggambar baru

  // sync toggle UI ke default
  document.querySelectorAll('#draw-mode-toggle button').forEach(function(btn) {
    btn.classList.toggle('active', btn.dataset.mode === 'corner4');
  });

  document.body.classList.add('drawing');
  document.getElementById('draw-bar').classList.add('active');
  updateDrawBarUI();
  showToast('Mode gambar: klik 4 sudut, atau ganti ke "Bebas" untuk bentuk tidak beraturan');
}

function cancelDrawing() {
  drawing = false;
  drawClicks = [];
  drawMarkers.forEach(function(m) { map.removeLayer(m); });
  drawMarkers = [];
  if (drawPreview) { map.removeLayer(drawPreview); drawPreview = null; }
  document.body.classList.remove('drawing');
  document.getElementById('draw-bar').classList.remove('active');
  const finishBtn = document.getElementById('btn-finish-draw');
  if (finishBtn) finishBtn.classList.remove('visible');
}

// Selesai gambar bebas (dipanggil dari tombol "Selesai")
function finishFreeDraw() {
  if (!drawing || drawMode !== 'free') return;
  if (drawClicks.length < 3) {
    showToast('Butuh minimal 3 titik untuk menyelesaikan');
    return;
  }
  setDrawBarText(drawClicks.length + ' titik selesai — silakan isi data petak');
  openModalWithCoords(drawClicks);
}

// Klik peta saat mode gambar aktif
map.on('click', function(e) {
  if (!drawing) return;

  // corner4: hard limit 4 klik
  if (drawMode === 'corner4' && drawClicks.length >= 4) return;

  const latlng = [e.latlng.lat, e.latlng.lng];
  drawClicks.push(latlng);

  // marker visual
  const icon = L.divIcon({
    className: '',
    html: '<div class="draw-marker"></div>',
    iconSize: [14, 14],
    iconAnchor: [7, 7]
  });
  const m = L.marker(e.latlng, { icon: icon, interactive: false }).addTo(map);
  drawMarkers.push(m);

  // preview polygon mulai dari titik ke-3
  if (drawClicks.length >= 3) {
    if (drawPreview) map.removeLayer(drawPreview);
    drawPreview = L.polygon(drawClicks, {
      color: selectedColor,
      weight: 2,
      fillColor: selectedColor,
      fillOpacity: 0.3,
      dashArray: '4 4'
    }).addTo(map);
  }

  updateDrawBarUI();

  // corner4: auto-finish saat titik ke-4
  if (drawMode === 'corner4' && drawClicks.length === 4) {
    openModalWithCoords(drawClicks);
  }
});

// ---- Modal handling ----
function openModalWithCoords(coords) {
  const overlay = document.getElementById('modal-overlay');
  if (!overlay) return;

  buildCausePicker();
  populatePPDropdowns();

  // tampilkan luas terdeteksi
  const ha = calcAreaHa(coords);
  const elArea = document.getElementById('modal-area-val');
  if (elArea) {
    if (ha < 1) {
      elArea.textContent = (ha * 10000).toFixed(0) + ' m² (' + ha.toFixed(3) + ' ha)';
    } else {
      elArea.textContent = ha.toFixed(2) + ' ha';
    }
  }

  // tampilkan koordinat
  const titleEl = document.getElementById('coords-title');
  if (titleEl) titleEl.textContent = 'Koordinat ' + coords.length + ' Titik';
  const list = document.getElementById('coords-list');
  if (list) {
    list.innerHTML = '';
    coords.forEach(function(c, i) {
      const item = document.createElement('div');
      item.className = 'coord-item';
      item.innerHTML =
        '<span>Titik ' + (i + 1) + '</span>' +
        c[0].toFixed(5) + ', ' + c[1].toFixed(5);
      list.appendChild(item);
    });
  }

  // reset form
  ['f-name','f-farmer','f-location','f-provinsi','f-kabupaten','f-kecamatan',
   'f-variety','f-planted','f-harvest-date','f-note'].forEach(function(id) {
    const el = document.getElementById(id);
    if (el) el.value = '';
  });
  const statusSel = document.getElementById('f-status');
  if (statusSel) statusSel.value = 'growing';
  const cropSel = document.getElementById('f-crop');
  if (cropSel) cropSel.value = 'rice';

  // Mode CREATE: reset chrome modal + tampilkan kembali area & koordinat
  editingFieldId = null;
  setModalChrome(false);

  overlay.classList.add('open');
}

// ---- Atur judul/tombol/visibilitas modal sesuai mode (edit vs buat baru) ----
function setModalChrome(isEdit) {
  var title = document.getElementById('modal-title');
  if (title) title.textContent = isEdit ? 'Edit Petak' : 'Data Petak Baru';
  var label = document.getElementById('btn-m-save-label');
  if (label) label.textContent = isEdit ? 'Simpan Perubahan' : 'Simpan Petak';
  // Koordinat & "luas terdeteksi" hanya relevan saat menggambar petak baru.
  var coordsBox = document.getElementById('coords-box');
  if (coordsBox) coordsBox.style.display = isEdit ? 'none' : '';
  var areaRow = document.getElementById('modal-area-row');
  if (areaRow) areaRow.style.display = isEdit ? 'none' : '';
}

// ---- Buka modal untuk EDIT petak aktif (prefill dari data field) ----
function openEditModal() {
  if (activeId === null) return;
  var field = FIELDS.find(function(f) { return f.id === activeId; });
  if (!field) return;

  editingFieldId = activeId;
  populatePPDropdowns(); // ensure variety datalist is ready
  buildCausePicker();

  function set(id, val) {
    var el = document.getElementById(id);
    if (el) el.value = (val == null ? '' : val);
  }
  set('f-name', (field.name || '').replace(/^Petak /, ''));
  set('f-farmer', field.farmer);
  set('f-location', field.location);
  set('f-provinsi', field.provinsi);
  set('f-kabupaten', field.kabupaten);
  set('f-kecamatan', field.kecamatan);
  set('f-crop', field.cropType || 'rice');
  set('f-variety', field.variety);
  set('f-planted', parseDateID(field.planted));
  set('f-harvest-date', parseDateID(field.harvest));
  set('f-status', field.status || 'growing');
  set('f-note', field.specialNote);

  selectedColor = field.color || '#1D9E75';

  // Centang faktor kerusakan yang sudah ada
  (field.damageCauses || []).forEach(function(k) {
    var cb = document.querySelector('#cause-picker input[value="' + k + '"]');
    if (cb && !cb.checked) {
      cb.checked = true;
      cb.dispatchEvent(new Event('change'));
    }
  });

  setModalChrome(true);
  document.getElementById('modal-overlay').classList.add('open');
}

function closeModal() {
  const overlay = document.getElementById('modal-overlay');
  if (overlay) overlay.classList.remove('open');
  editingFieldId = null;
  // jika user batal sesudah selesai gambar 4 titik → bersihkan preview
  cancelDrawing();
}

// Klik di luar modal-content menutup modal
document.getElementById('modal-overlay').addEventListener('click', function(e) {
  if (e.target.id === 'modal-overlay') closeModal();
});

// ---- Format tanggal: "2025-01-10" → "10 Jan 2025" ----
var MONTHS_ID = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function formatDateID(iso) {
  if (!iso) return '-';
  const parts = iso.split('-');
  if (parts.length !== 3) return iso;
  return parseInt(parts[2], 10) + ' ' + MONTHS_ID[parseInt(parts[1], 10) - 1] + ' ' + parts[0];
}

// ---- Kebalikan formatDateID: "10 Jan 2025" → "2025-01-10" (untuk <input date>) ----
function parseDateID(s) {
  if (!s || typeof s !== 'string') return '';
  const p = s.trim().split(/\s+/);
  if (p.length !== 3) return '';
  const mi = MONTHS_ID.indexOf(p[1]);
  const d = parseInt(p[0], 10);
  if (mi < 0 || isNaN(d)) return '';
  return p[2] + '-' + ('0' + (mi + 1)).slice(-2) + '-' + ('0' + d).slice(-2);
}

// ---- Simpan petak baru ----
function saveNewField() {
  var isEdit = editingFieldId !== null;

  if (!isEdit && drawClicks.length < 3) {
    showToast('Gambar dulu polygon (minimal 3 titik) pada peta');
    return;
  }

  const name      = (document.getElementById('f-name').value || '').trim();
  const farmer    = (document.getElementById('f-farmer').value || '').trim();
  const location  = (document.getElementById('f-location').value || '').trim();
  const provinsi  = (document.getElementById('f-provinsi').value || '').trim();
  const kabupaten = (document.getElementById('f-kabupaten').value || '').trim();
  const kecamatan = (document.getElementById('f-kecamatan').value || '').trim();
  const cropType  = document.getElementById('f-crop').value || 'rice';
  const variety   = (document.getElementById('f-variety').value || '').trim();
  const planted   = document.getElementById('f-planted').value;
  const harvest   = document.getElementById('f-harvest-date').value;
  const status    = document.getElementById('f-status').value || 'growing';
  const note      = (document.getElementById('f-note').value || '').trim();
  const causes    = getSelectedCauses();
  const defaultNDVI = causes.length > 0 ? 0.45 : 0.70;
  const yieldV    = Math.max(1.0, Math.round(defaultNDVI * 8.5 * 10) / 10);

  if (!name) { showToast('Nama petak wajib diisi'); return; }

  var token = getToken();
  if (!token) { showToast('Sesi habis, silakan login ulang'); return; }

  var saveBtn = document.getElementById('btn-m-save');
  if (saveBtn) saveBtn.disabled = true;

  // ---- Mode EDIT: update via PUT (koordinat/area/NDVI tidak diubah) ----
  if (isEdit) {
    var editId = editingFieldId;
    var updateBody = {
      name: name.startsWith('Petak ') ? name : ('Petak ' + name),
      farmer: farmer,
      crop_type: cropType,
      variety: variety || null,
      status: status,
      location: location,
      provinsi: provinsi,
      kabupaten: kabupaten,
      kecamatan: kecamatan,
      special_note: note || null,
      planted: planted ? formatDateID(planted) : null,
      harvest: harvest ? formatDateID(harvest) : null,
      damage_causes: causes
    };
    fetch(FIELDS_API_BASE + '/api/fields/' + editId, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token },
      body: JSON.stringify(updateBody)
    })
    .then(function(res) {
      if (!res.ok) {
        return res.json().then(function(d) { throw new Error(d.detail || 'Gagal memperbarui petak'); });
      }
      return res.json();
    })
    .then(function(data) {
      var field = apiFieldToJS(data);
      var idx = FIELDS.findIndex(function(f) { return f.id === editId; });
      if (idx >= 0) FIELDS[idx] = field;

      // Sinkronkan peta + sidebar dengan data baru
      var poly = polygons[editId];
      if (poly) {
        poly.setStyle(getStyle(field, editId === activeId));
        poly.setPopupContent(makePopupHTML(field));
      }
      var item = document.querySelector('.field-item[data-id="' + editId + '"]');
      if (item) item.innerHTML = buildFieldItemHTML(field);

      document.getElementById('modal-overlay').classList.remove('open');
      editingFieldId = null;

      updateHeaderStats();
      rebuildFieldJump();
      renderImageMarkers();  // label marker ikut nama petak yang baru
      if (activeId === editId) activateField(editId);  // refresh panel detail
      showToast('Petak "' + field.name + '" diperbarui');
    })
    .catch(function(err) {
      showToast('Error: ' + err.message);
      console.error('[saveNewField/edit]', err);
    })
    .finally(function() {
      if (saveBtn) saveBtn.disabled = false;
    });
    return;
  }

  const today = new Date();
  const todayLabel = today.getDate() + ' ' + MONTHS_ID[today.getMonth()] + ' ' + today.getFullYear();

  // Build API request body (snake_case untuk backend)
  var apiBody = {
    name: name.startsWith('Petak ') ? name : ('Petak ' + name),
    color: '#1D9E75',
    farmer: farmer,
    crop_type: cropType,
    variety: variety || null,
    status: status,
    location: location,
    provinsi: provinsi,
    kabupaten: kabupaten,
    kecamatan: kecamatan,
    special_note: note || null,
    planted: planted ? formatDateID(planted) : null,
    harvest: harvest ? formatDateID(harvest) : null,
    yield_per_ha: yieldV,
    avg_ndvi: defaultNDVI,
    damage_percent: causes.length > 0 ? 20 : 5,
    last_monitoring: todayLabel,
    damage_causes: causes,
    coords: drawClicks.slice(),
    weather: null
  };

  fetch(FIELDS_API_BASE + '/api/fields', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': 'Bearer ' + token
    },
    body: JSON.stringify(apiBody)
  })
  .then(function(res) {
    if (!res.ok) {
      return res.json().then(function(data) {
        throw new Error(data.detail || 'Gagal menyimpan petak');
      });
    }
    return res.json();
  })
  .then(function(data) {
    // Convert API response ke format JS camelCase
    var field = apiFieldToJS(data);

    FIELDS.push(field);
    addFieldToMapAndSidebar(field);

    // bersihkan state gambar
    if (drawPreview) { map.removeLayer(drawPreview); drawPreview = null; }
    drawMarkers.forEach(function(m) { map.removeLayer(m); });
    drawMarkers = [];
    drawClicks = [];
    drawing = false;
    document.body.classList.remove('drawing');
    document.getElementById('draw-bar').classList.remove('active');
    var finishBtn = document.getElementById('btn-finish-draw');
    if (finishBtn) finishBtn.classList.remove('visible');

    document.getElementById('modal-overlay').classList.remove('open');

    updateHeaderStats();
    rebuildFieldJump();
    activateField(field.id);
    map.fitBounds(polygons[field.id].getBounds(), { padding: [40, 40] });
    showToast('Petak "' + field.name + '" berhasil disimpan');
  })
  .catch(function(err) {
    showToast('Error: ' + err.message);
    console.error('[saveNewField]', err);
  })
  .finally(function() {
    if (saveBtn) saveBtn.disabled = false;
  });
}

// ---- Helper: render satu field ke map+sidebar (dipakai saveNewField) ----
function addFieldToMapAndSidebar(field) {
  const poly = L.polygon(field.coords, getStyle(field, false)).addTo(map);
  polygons[field.id] = poly;
  poly.bindPopup(makePopupHTML(field), { offset: [0, -4] });

  poly.on('click', function() {
    if (drawing) return; // saat menggambar, jangan aktifkan petak lain
    activateField(field.id);
    poly.openPopup();
  });
  poly.on('mouseover', function() {
    if (activeId !== field.id) poly.setStyle({ fillOpacity: 0.44 });
  });
  poly.on('mouseout', function() {
    if (activeId !== field.id) poly.setStyle(getStyle(field, false));
  });

  const item = document.createElement('div');
  item.className  = 'field-item';
  item.dataset.id = field.id;
  item.innerHTML  = buildFieldItemHTML(field);

  item.addEventListener('click', function() {
    activateField(field.id);
    map.fitBounds(poly.getBounds(), { padding: [40, 40] });
    poly.openPopup();
  });

  document.getElementById('field-list').appendChild(item);
}

// ---- Hapus field aktif ----
function deleteActiveField() {
  if (activeId === null) return;
  const field = FIELDS.find(function(f) { return f.id === activeId; });
  if (!field) return;

  if (!confirm('Hapus petak "' + field.name + '"?')) return;

  var token = getToken();
  if (!token) { showToast('Sesi habis, silakan login ulang'); return; }

  var deleteBtn = document.getElementById('btn-delete');
  if (deleteBtn) deleteBtn.disabled = true;

  fetch(FIELDS_API_BASE + '/api/fields/' + activeId, {
    method: 'DELETE',
    headers: { 'Authorization': 'Bearer ' + token }
  })
  .then(function(res) {
    if (!res.ok && res.status !== 204) {
      return res.json().then(function(data) {
        throw new Error(data.detail || 'Gagal menghapus petak');
      });
    }

    // Hapus dari peta
    if (polygons[activeId]) {
      map.removeLayer(polygons[activeId]);
      delete polygons[activeId];
    }
    // Hapus dari sidebar
    var item = document.querySelector('.field-item[data-id="' + activeId + '"]');
    if (item) item.remove();

    // Hapus dari array lokal
    var idx = FIELDS.findIndex(function(f) { return f.id === activeId; });
    if (idx >= 0) FIELDS.splice(idx, 1);

    // Hapus citra milik petak ini: overlay + marker label (L1, L2, …) + entri IMAGES
    if (fieldImageOverlays[activeId]) {
      map.removeLayer(fieldImageOverlays[activeId]);
      delete fieldImageOverlays[activeId];
    }
    if (fieldNdviOverlays[activeId]) {
      map.removeLayer(fieldNdviOverlays[activeId]);
      delete fieldNdviOverlays[activeId];
    }
    delete fieldsWithImages[activeId];
    IMAGES.forEach(function(im) {
      if (im.fieldId === activeId && imageMarkers[im.id]) {
        map.removeLayer(imageMarkers[im.id]);
        delete imageMarkers[im.id];
      }
    });
    IMAGES = IMAGES.filter(function(im) { return im.fieldId !== activeId; });

    // Sembunyikan panel detail
    document.getElementById('popup-panel').style.display = 'none';
    activeId = null;

    updateHeaderStats();
    rebuildFieldJump();
    showToast('Petak "' + field.name + '" dihapus');
  })
  .catch(function(err) {
    showToast('Error: ' + err.message);
    console.error('[deleteActiveField]', err);
  })
  .finally(function() {
    if (deleteBtn) deleteBtn.disabled = false;
  });
}
// ====================================================
// INIT APP: fetch fields dari API, render peta + sidebar
// setLayer('rgb') dipanggil di dalam renderAllFields()
// ====================================================

// ============================================================
// STAGE B5b — Image markers on map + upload
// ============================================================

// ---- Map API image response ke format JS ----
function apiImageToJS(img) {
  return {
    id:               img.id,
    userId:           img.user_id,
    fieldId:          img.field_id,
    originalFilename: img.original_filename,
    storedFilename:   img.stored_filename,
    fileSize:         img.file_size,
    latitude:         img.latitude,
    longitude:        img.longitude,
    altitude:         img.altitude,
    cameraModel:      img.camera_model,
    captureDate:      img.capture_date,
    imageWidth:       img.image_width,
    imageHeight:      img.image_height,
    gimbalPitch:      img.gimbal_pitch,
    gimbalYaw:        img.gimbal_yaw,
    flightAltitude:   img.flight_altitude,
    autoLinked:       img.auto_linked,
    fieldName:        img.field_name,
    imageUrl:         img.image_url,
    ndviImageUrl:     img.ndvi_image_url || null,
    ndviClasses:      img.ndvi_classes   || null,
    createdAt:        img.created_at
  };
}

// ---- Load images dari API ----
function loadImagesFromAPI() {
  var token = getToken();
  if (!token) return Promise.reject('no token');

  return fetch(FIELDS_API_BASE + '/api/images', {
    headers: { 'Authorization': 'Bearer ' + token }
  })
  .then(function(res) {
    if (!res.ok) throw new Error('API error: ' + res.status);
    return res.json();
  })
  .then(function(data) {
    return data.map(apiImageToJS);
  });
}

// ---- Escape teks untuk dipakai di innerHTML label ----
function escapeHTML(s) {
  return String(s).replace(/[&<>"]/g, function(c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
  });
}

// ---- Label marker icon (mengikuti Nama Petak, lebar otomatis) ----
function makeLabelIcon(label, linked) {
  // iconSize null → lebar mengikuti teks; .label-marker pakai translate(-50%,-50%)
  // (di CSS) supaya tetap ter-pusat di titik koordinat.
  return L.divIcon({
    className: '',
    html: '<div class="label-marker' + (linked ? ' linked' : '') + '">' + escapeHTML(label) + '</div>',
    iconSize: null,
    iconAnchor: [0, 0],
    popupAnchor: [0, -14]
  });
}

// ---- Label marker = Nama Petak (tanpa prefix "Petak "), fallback L+index ----
function getImageLabel(img, index) {
  var field = img.fieldId ? FIELDS.find(function(f) { return f.id === img.fieldId; }) : null;
  var name = (field && field.name) || img.fieldName;
  if (name) return name.replace(/^Petak /, '');
  return 'L' + (index + 1);
}

// ---- Minimal popup (metadata only, no thumbnail — image shows as overlay) ----
function makeImageInfoHTML(img, label) {
  var field = img.fieldId ? FIELDS.find(function(f) { return f.id === img.fieldId; }) : null;

  var row = function(k, v) {
    return '<tr><td style="color:#888;padding:2px 8px 2px 0;white-space:nowrap">' + k +
      '</td><td style="text-align:right;color:#111;font-weight:500">' + v + '</td></tr>';
  };

  var html = '<div class="img-info-popup">';
  html += '<strong>' + label +
    (field ? ' — ' + field.name : (img.fieldName ? ' — ' + img.fieldName : '')) +
    '</strong><br/>';

  if (field) {
    // Informasi lengkap field (field ini di-generate dari citra yang diupload)
    var loc = [field.location, field.kecamatan, field.kabupaten, field.provinsi]
      .filter(function(x) { return x; }).join(', ');
    html += '<table style="width:100%;font-size:12px;border-collapse:collapse;margin-top:4px">';
    html += row('Petani', field.farmer || '–');
    if (loc) html += row('Lokasi', loc);
    html += row('Luas', (field.areaHa != null ? field.areaHa.toFixed(2) : '–') + ' ha');
    html += row('Tanaman', (CROP_LABEL[field.cropType] || field.cropType || '–') +
      (field.variety ? ' · ' + field.variety : ''));
    html += row('NDVI', field.avgNDVI != null ? field.avgNDVI.toFixed(2) : '–');
    html += row('Kesehatan', HEALTH_LABEL[field.healthCategory] || '–');
    html += '</table>';
  } else if (img.fieldName) {
    html += '<span class="img-info-detail">' + img.fieldName + ' (memuat data…)</span><br/>';
  }

  // Metadata citra sumber (footnote kecil)
  html += '<div style="margin-top:6px;border-top:1px solid #eee;padding-top:4px">';
  html += '<span class="img-info-detail">Citra: ' + img.originalFilename + '</span><br/>';
  if (img.cameraModel)    html += '<span class="img-info-detail">Kamera: ' + img.cameraModel + '</span><br/>';
  if (img.flightAltitude) html += '<span class="img-info-detail">Alt: ' + img.flightAltitude + 'm</span>';
  if (img.captureDate)    html += '<span class="img-info-detail"> · ' + img.captureDate + '</span>';
  var fp = calcImageBounds(img);
  if (fp) {
    html += '<br/><span class="img-info-detail">Cakupan: ~' + Math.round(fp.groundW) + 'm × ' + Math.round(fp.groundH) + 'm</span>';
  }
  html += '</div></div>';
  return html;
}

// ---- Overlay satu citra ke field-nya (dipakai render awal + instant upload) ----
// Return true jika overlay dibuat/dijadwalkan, false jika field belum siap.
function overlayImageOnField(img) {
  if (!img.fieldId || !img.latitude || !img.longitude) return false;

  var field = FIELDS.find(function(f) { return f.id === img.fieldId; });
  if (!field || !field.coords || field.coords.length < 3) return false;

  // Bounding box dari polygon yang sudah terotasi (dari backend)
  var lats = field.coords.map(function(c) { return c[0]; });
  var lngs = field.coords.map(function(c) { return c[1]; });
  var bounds = [
    [Math.min.apply(null, lats), Math.min.apply(null, lngs)],
    [Math.max.apply(null, lats), Math.max.apply(null, lngs)]
  ];

  // Pre-rotate dan overlay (guard internal cegah duplikat per field)
  preRotateAndOverlay(FIELDS_API_BASE + img.imageUrl, bounds, img.gimbalYaw || 0, img.fieldId, fieldImageOverlays);
  if (img.ndviImageUrl) {
    preRotateAndOverlay(FIELDS_API_BASE + img.ndviImageUrl, bounds, img.gimbalYaw || 0, img.fieldId, fieldNdviOverlays);
  }
  fieldsWithImages[img.fieldId] = true;

  // Polygon jadi transparan begitu punya image
  var poly = polygons[img.fieldId];
  if (poly) poly.setStyle(getStyle(field, img.fieldId === activeId));
  return true;
}

// ---- Overlay instan saat upload (pakai footprint EXIF citra, tanpa perlu
//      field lokal). Bounds = rotated bounding-box agar persis sama dengan
//      overlay permanen (yang pakai bbox polygon field dari backend). ----
function overlayImageInstant(img) {
  if (!img.fieldId || img.latitude == null || img.longitude == null) return false;
  var fp = calcImageBounds(img);
  if (!fp) return false;

  var rad  = (fp.rotation || 0) * Math.PI / 180;
  var cosA = Math.abs(Math.cos(rad));
  var sinA = Math.abs(Math.sin(rad));
  var bboxW = fp.groundW * cosA + fp.groundH * sinA;  // meter
  var bboxH = fp.groundW * sinA + fp.groundH * cosA;  // meter

  var latRad = img.latitude * Math.PI / 180;
  var dLat = (bboxH / 2) / 111320;
  var dLng = (bboxW / 2) / (111320 * Math.cos(latRad));
  var bounds = [
    [img.latitude - dLat, img.longitude - dLng],
    [img.latitude + dLat, img.longitude + dLng]
  ];

  preRotateAndOverlay(FIELDS_API_BASE + img.imageUrl, bounds, fp.rotation, img.fieldId, fieldImageOverlays);
  if (img.ndviImageUrl) {
    preRotateAndOverlay(FIELDS_API_BASE + img.ndviImageUrl, bounds, fp.rotation, img.fieldId, fieldNdviOverlays);
  }
  fieldsWithImages[img.fieldId] = true;
  return true;
}

// ---- Render actual drone images on fields (permanent, no toggle) ----
function renderFieldImageOverlays() {
  Object.keys(fieldImageOverlays).forEach(function(id) {
    map.removeLayer(fieldImageOverlays[id]);
    delete fieldImageOverlays[id];
  });
  Object.keys(fieldNdviOverlays).forEach(function(id) {
    map.removeLayer(fieldNdviOverlays[id]);
    delete fieldNdviOverlays[id];
  });
  fieldsWithImages = {};

  IMAGES.forEach(function(img) { overlayImageOnField(img); });

  console.log('[overlay] Rendered', Object.keys(fieldsWithImages).length, 'permanent image overlays');
}

// ---- Pre-rotate image pada canvas lalu overlay ke peta (sekali, permanent) ----
// store: objek cache tujuan (fieldImageOverlays atau fieldNdviOverlays)
function preRotateAndOverlay(imageUrl, bounds, yawDeg, fieldId, store) {
  store = store || fieldImageOverlays;
  var isNdvi = (store === fieldNdviOverlays);

  // Jangan buat ulang jika sudah ada
  if (store[fieldId]) return;

  // Fallback: overlay polos tanpa rotasi — tampil tanpa crossOrigin agar
  // tidak diblokir CORS (display-only, tidak butuh canvas access).
  function addPlainOverlay(reason) {
    // Baca currentLayer SEKARANG (saat onload, bukan saat fungsi dipanggil)
    var opacity = isNdvi ? (currentLayer === 'ndvi' ? 0.88 : 0) : (currentLayer === 'rgb' ? 0.92 : 0);
    var overlay = L.imageOverlay(imageUrl, bounds, {
      opacity: opacity,
      interactive: false,
      zIndex: isNdvi ? 401 : 400
    }).addTo(map);
    store[fieldId] = overlay;
    console.warn('[overlay] field', fieldId, '→ plain overlay (' + reason + ')');
  }

  var imgEl = new Image();
  imgEl.crossOrigin = 'anonymous';  // needed for canvas toDataURL (rotation)

  imgEl.onload = function() {
    try {
      var w = imgEl.naturalWidth;
      var h = imgEl.naturalHeight;
      var rad = yawDeg * Math.PI / 180;
      var cosA = Math.abs(Math.cos(rad));
      var sinA = Math.abs(Math.sin(rad));
      var newW = Math.ceil(w * cosA + h * sinA);
      var newH = Math.ceil(w * sinA + h * cosA);

      // Batasi resolusi canvas — cukup untuk tampil di peta, PNG tetap ringan.
      var MAX_DIM = 2048;
      var scale = Math.min(1, MAX_DIM / Math.max(newW, newH));
      var cw = Math.ceil(newW * scale);
      var ch = Math.ceil(newH * scale);

      var canvas = document.createElement('canvas');
      canvas.width = cw;
      canvas.height = ch;
      var ctx = canvas.getContext('2d');
      ctx.translate(cw / 2, ch / 2);
      ctx.rotate(rad);
      ctx.scale(scale, scale);
      ctx.drawImage(imgEl, -w / 2, -h / 2, w, h);

      // PNG (bukan JPEG) supaya sudut transparan hasil rotasi TETAP transparan.
      // JPEG tidak punya alpha → area kosong jadi HITAM (penyebab border hitam).
      // toDataURL melempar SecurityError jika canvas "tainted" (gambar
      // cross-origin tanpa header CORS yang benar / ter-cache non-CORS).
      var rotatedUrl = canvas.toDataURL('image/png');

      // Baca currentLayer SEKARANG (saat onload, bukan saat fungsi dipanggil)
      var opacity = isNdvi ? (currentLayer === 'ndvi' ? 0.88 : 0) : (currentLayer === 'rgb' ? 0.92 : 0);
      var overlay = L.imageOverlay(rotatedUrl, bounds, {
        opacity: opacity,
        interactive: false,
        zIndex: isNdvi ? 401 : 400
      }).addTo(map);
      store[fieldId] = overlay;
      console.log('[overlay] field', fieldId, isNdvi ? '→ NDVI overlay OK' : '→ rotated overlay OK');
    } catch (err) {
      console.warn('[overlay] canvas failed for field', fieldId, '-', err.message);
      addPlainOverlay('canvas/CORS error');
    }
  };

  imgEl.onerror = function() {
    addPlainOverlay('image load error');
  };

  imgEl.src = imageUrl;
}

// ---- Render semua image markers ke peta ----
function renderImageMarkers() {
  // Hapus marker lama
  Object.keys(imageMarkers).forEach(function(id) {
    map.removeLayer(imageMarkers[id]);
    delete imageMarkers[id];
  });
  hideImageOverlay();

  IMAGES.forEach(function(img, index) {
    if (img.latitude == null || img.longitude == null) return;

    var isLinked = img.autoLinked === 'true';
    var label = getImageLabel(img, index);
    var marker = L.marker([img.latitude, img.longitude], {
      icon: makeLabelIcon(label, isLinked),
      zIndexOffset: 1000
    }).addTo(map);

    marker.bindPopup(makeImageInfoHTML(img, label), {
      maxWidth: 250,
      offset: [0, -4]
    });

    imageMarkers[img.id] = marker;
  });
}

// ---- Upload progress bar (dibuat dinamis, tanpa edit HTML/CSS) ----
function showUploadProgress(processed, total) {
  var bar = document.getElementById('upload-progress');
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'upload-progress';
    bar.style.cssText = 'position:fixed;bottom:20px;left:50%;transform:translateX(-50%);' +
      'z-index:9999;background:#111;color:#fff;padding:10px 16px;border-radius:8px;' +
      'font:13px sans-serif;box-shadow:0 4px 16px rgba(0,0,0,.3);min-width:240px';
    bar.innerHTML =
      '<div id="upload-progress-label" style="margin-bottom:6px"></div>' +
      '<div style="background:#333;border-radius:4px;height:6px;overflow:hidden">' +
        '<div id="upload-progress-fill" style="background:#1D9E75;height:100%;width:0;transition:width .2s"></div>' +
      '</div>';
    document.body.appendChild(bar);
  }
  var pct = total ? Math.round((processed / total) * 100) : 0;
  document.getElementById('upload-progress-label').textContent =
    'Mengupload citra ' + processed + '/' + total + ' (' + pct + '%)';
  document.getElementById('upload-progress-fill').style.width = pct + '%';
  bar.style.display = 'block';
}

function hideUploadProgress() {
  var bar = document.getElementById('upload-progress');
  if (bar) bar.style.display = 'none';
}

// ---- Zoom ke field yang baru diisi citra (fallback ke titik gambar) ----
function zoomToUploadedImage(img) {
  if (!img) return;
  var poly = img.fieldId ? polygons[img.fieldId] : null;
  if (poly) {
    map.flyToBounds(poly.getBounds(), { padding: [40, 40], duration: 0.8 });
  } else if (img.latitude != null && img.longitude != null) {
    map.flyTo([img.latitude, img.longitude], 16, { duration: 0.8 });
  }
}

// ---- Handle file upload (dipanggil dari input onchange) ----
function handleImageUpload(files) {
  if (!files || files.length === 0) return;

  var token = getToken();
  if (!token) {
    showToast('Sesi habis, silakan login ulang');
    return;
  }

  var btn = document.getElementById('btn-upload');
  if (btn) btn.disabled = true;

  var total = files.length;
  var done = 0;
  var errors = 0;
  var lastImg = null;  // citra terakhir yang sukses → target auto-zoom

  showUploadProgress(0, total);

  // Upload satu per satu (sequential agar server tidak kewalahan)
  function uploadNext(i) {
    if (i >= total) {
      // Semua selesai
      if (btn) btn.disabled = false;
      // Reset file input agar bisa upload file yang sama lagi
      document.getElementById('file-upload').value = '';
      hideUploadProgress();

      if (errors > 0) {
        showToast('Selesai: ' + done + ' berhasil, ' + errors + ' gagal');
      } else {
        showToast(done + ' gambar berhasil diupload');
      }

      // Reload fields karena upload bisa auto-create field baru,
      // lalu zoom ke field citra terakhir (polygon-nya baru ada setelah reload).
      loadFieldsFromAPI().then(function(fields) {
        FIELDS = fields;
        renderAllFields();
        renderImageMarkers();        // rebuild popups → now carry field info
        renderFieldImageOverlays();  // align overlays to final field polygons
        console.log('[upload] Fields refreshed:', FIELDS.length);
        zoomToUploadedImage(lastImg);
      }).catch(function() {
        zoomToUploadedImage(lastImg);
      });

      return;
    }

    var formData = new FormData();
    formData.append('file', files[i]);

    fetch(FIELDS_API_BASE + '/api/images/upload', {
      method: 'POST',
      headers: { 'Authorization': 'Bearer ' + token },
      body: formData
    })
    .then(function(res) {
      if (!res.ok) {
        return res.json().then(function(data) {
          throw new Error(data.detail || 'Upload gagal');
        });
      }
      return res.json();
    })
    .then(function(data) {
      var img = apiImageToJS(data);
      IMAGES.push(img);
      lastImg = img;

      // Tambah marker ke peta
      if (img.latitude != null && img.longitude != null) {
        var isLinked = img.autoLinked === 'true';
        var imgIndex = IMAGES.length - 1;
        var label = getImageLabel(img, imgIndex);
        var marker = L.marker([img.latitude, img.longitude], {
          icon: makeLabelIcon(label, isLinked),
          zIndexOffset: 1000
        }).addTo(map);
        marker.bindPopup(makeImageInfoHTML(img, label), { maxWidth: 250, offset: [0, -4] });

        imageMarkers[img.id] = marker;
      }

      // Instant overlay: paint langsung dari footprint EXIF citra, tak perlu
      // tunggu field auto-create ter-load. Reload di akhir tetap menyelaraskan
      // ke polygon field final (bounds identik, jadi mulus).
      overlayImageInstant(img);

      var linkedMsg = img.autoLinked === 'true' ? ' → ' + img.fieldName : '';
      console.log('[upload] ' + img.originalFilename + ' (' + img.latitude + ', ' + img.longitude + ')' + linkedMsg);
      done++;
    })
    .catch(function(err) {
      console.error('[upload] Error:', files[i].name, err.message);
      errors++;
    })
    .finally(function() {
      showUploadProgress(done + errors, total);
      uploadNext(i + 1);
    });
  }

  uploadNext(0);
}

// ============================================================
// STAGE B5c — Image overlay on map
// ============================================================

// ---- Camera sensor specs per drone model ----
// sensor_w, sensor_h dalam mm; focal dalam mm
var CAMERA_SPECS = {
  // DJI Mavic 3 Multispectral (M3M) — RGB camera
  'M3M':          { sensor_w: 17.3, sensor_h: 13.0, focal: 12.29 },
  'FC3582':       { sensor_w: 17.3, sensor_h: 13.0, focal: 12.29 },  // M3M internal code
  // DJI Mavic 3 (standard/cine)
  'L2D-20c':      { sensor_w: 17.3, sensor_h: 13.0, focal: 12.29 },
  // DJI Mavic 3 Enterprise
  'M3E':          { sensor_w: 17.3, sensor_h: 13.0, focal: 12.29 },
  // DJI Air 2S
  'FC3411':       { sensor_w: 13.2, sensor_h: 8.8, focal: 8.4 },
  // DJI Phantom 4 Pro
  'FC6310':       { sensor_w: 13.2, sensor_h: 8.8, focal: 8.8 },
  // DJI Phantom 4 RTK
  'FC6310R':      { sensor_w: 13.2, sensor_h: 8.8, focal: 8.8 },
  // Default fallback (1" sensor, ~8.8mm focal)
  '_default':     { sensor_w: 13.2, sensor_h: 8.8, focal: 8.8 },
};

// State untuk overlay aktif
var activeOverlay = null;       // L.imageOverlay yang sedang ditampilkan
var activeOverlayId = null;     // image id dari overlay aktif

// ---- Hitung ground footprint bounds dari metadata gambar ----
function calcImageBounds(img) {
  /*
   * Untuk foto nadir (gimbal pitch ≈ -90°), ground footprint dihitung:
   *   ground_width  = (sensor_w / focal) × altitude  (dalam meter)
   *   ground_height = (sensor_h / focal) × altitude  (dalam meter)
   *
   * Lalu konversi meter → derajat lat/lng:
   *   1° lat ≈ 111320 m
   *   1° lng ≈ 111320 × cos(lat) m
   */
  if (!img.latitude || !img.longitude) return null;

  var alt = img.flightAltitude || img.altitude;
  if (!alt || alt <= 0) return null;

  // Cari camera spec
  var spec = CAMERA_SPECS[img.cameraModel] || CAMERA_SPECS['_default'];

  // Ground footprint dalam meter
  var groundW = (spec.sensor_w / spec.focal) * alt;
  var groundH = (spec.sensor_h / spec.focal) * alt;

  // Konversi meter → derajat
  var latRad  = img.latitude * Math.PI / 180;
  var dLat    = (groundH / 2) / 111320;
  var dLng    = (groundW / 2) / (111320 * Math.cos(latRad));

  // Bounds tanpa rotasi (axis-aligned)
  var south = img.latitude - dLat;
  var north = img.latitude + dLat;
  var west  = img.longitude - dLng;
  var east  = img.longitude + dLng;

  return {
    bounds: [[south, west], [north, east]],
    rotation: img.gimbalYaw || 0,
    groundW: groundW,
    groundH: groundH
  };
}

// ---- Tampilkan image overlay di peta ----
function showImageOverlay(img) {
  // Hapus overlay lama jika ada
  hideImageOverlay();

  var fp = calcImageBounds(img);
  if (!fp) {
    showToast('Tidak bisa overlay: data altitude tidak tersedia');
    return;
  }

  var imageUrl = FIELDS_API_BASE + img.imageUrl;

  activeOverlay = L.imageOverlay(imageUrl, fp.bounds, {
    opacity: 0.75,
    interactive: true,
    zIndex: 600
  }).addTo(map);

  activeOverlayId = img.id;

  // Terapkan rotasi CSS jika ada yaw
  if (fp.rotation && Math.abs(fp.rotation) > 1) {
    // Tunggu overlay ter-render, lalu rotasi via CSS
    setTimeout(function() {
      var el = activeOverlay.getElement();
      if (el) {
        el.style.transformOrigin = 'center center';
        el.style.transform = 'rotate(' + fp.rotation + 'deg)';
      }
    }, 50);
  }

  console.log('[overlay] Showing:', img.originalFilename,
    'footprint:', Math.round(fp.groundW) + 'm ×', Math.round(fp.groundH) + 'm',
    'rotation:', fp.rotation + '°');
}

// ---- Sembunyikan overlay aktif ----
function hideImageOverlay() {
  if (activeOverlay) {
    map.removeLayer(activeOverlay);
    activeOverlay = null;
    activeOverlayId = null;
  }
}

// ---- Toggle overlay untuk satu gambar (dipanggil dari marker click) ----
function toggleImageOverlay(img) {
  if (activeOverlayId === img.id) {
    hideImageOverlay();
  } else {
    showImageOverlay(img);
  }
}

// ====================================================
// UPLOAD MODAL (Wireframe Desain 1) — Tambah Petak
// ====================================================

var _umRGBFile     = null;
var _umNDVIFile    = null;
var _umUploadDone  = false;   // true once backend confirms 100%
var _umLastImg     = null;    // image response from last successful upload

function openUploadModal() {
  document.getElementById('um-name').value   = '';
  document.getElementById('um-farmer').value = '';
  document.getElementById('um-rgb-file').value  = '';
  document.getElementById('um-ndvi-file').value = '';
  _umRGBFile    = null;
  _umNDVIFile   = null;
  _umUploadDone = false;
  _umLastImg    = null;
  _setUMBoxState('rgb', false, null);
  _setUMBoxState('ndvi', false, null);
  _setUMProgress(null, 0);
  document.getElementById('um-selesai').disabled = true;
  document.getElementById('upload-modal-overlay').classList.add('open');
  populatePPDropdowns();
}

function closeUploadModal() {
  document.getElementById('upload-modal-overlay').classList.remove('open');
  _umRGBFile  = null;
  _umNDVIFile = null;
}

// Close on backdrop click
document.getElementById('upload-modal-overlay').addEventListener('click', function(e) {
  if (e.target.id === 'upload-modal-overlay') closeUploadModal();
});

function _setUMBoxState(type, hasFile, filename) {
  var box  = document.getElementById('um-' + type + '-box');
  var plus = document.getElementById('um-' + type + '-plus');
  if (!box) return;
  if (hasFile) {
    box.classList.add('has-file');
    if (plus) plus.textContent = '✓';
  } else {
    box.classList.remove('has-file');
    if (plus) plus.textContent = '+';
  }
}

function _setUMProgress(filename, pct) {
  var row    = document.getElementById('um-progress-row');
  var fnEl   = document.getElementById('um-filename');
  var fillEl = document.getElementById('um-bar-fill');
  var pctEl  = document.getElementById('um-pct');
  if (filename) {
    if (row)    row.classList.add('visible');
    if (fnEl)   fnEl.textContent = filename;
    if (fillEl) fillEl.style.width = pct + '%';
    if (pctEl)  pctEl.textContent = pct + '%';
  } else {
    if (row) row.classList.remove('visible');
  }
}

function onRGBSelected(input) {
  var file = input.files[0];
  if (!file) return;
  _umRGBFile    = file;
  _umUploadDone = false;
  _umLastImg    = null;
  _setUMBoxState('rgb', true, file.name);
  _setUMProgress(file.name, 0);
  document.getElementById('um-selesai').disabled = true;  // disabled until 100%
  _startUpload();   // auto-upload on file select
}

function onNDVISelected(input) {
  var file = input.files[0];
  if (!file) return;
  _umNDVIFile = file;
  _setUMBoxState('ndvi', true, file.name);
}

// Called automatically when RGB file is selected
function _startUpload() {
  if (!_umRGBFile) return;

  var fieldName  = (document.getElementById('um-name').value || '').trim();
  var farmerName = (document.getElementById('um-farmer').value || '').trim();
  var token = getToken();
  if (!token) { showToast('Sesi habis, silakan login ulang'); return; }

  // Show pulsing animation — upload in progress
  _setUMProgress(_umRGBFile.name, 0);
  var fillEl = document.getElementById('um-bar-fill');
  if (fillEl) fillEl.classList.add('uploading');

  var formData = new FormData();
  formData.append('file', _umRGBFile);
  if (_umNDVIFile) formData.append('ndvi_file', _umNDVIFile);
  if (fieldName)   formData.append('field_name', fieldName);
  if (farmerName)  formData.append('farmer_name', farmerName);

  fetch(FIELDS_API_BASE + '/api/images/upload', {
    method: 'POST',
    headers: { 'Authorization': 'Bearer ' + token },
    body: formData
  })
  .then(function(res) {
    if (!res.ok) return res.json().then(function(d) { throw new Error(d.detail || 'Upload gagal'); });
    return res.json();
  })
  .then(function(data) {
    if (fillEl) fillEl.classList.remove('uploading');
    _umLastImg    = apiImageToJS(data);
    _umUploadDone = true;
    _setUMProgress(_umRGBFile.name, 100);
    // Start rendering the overlay immediately — don't wait for Selesai click
    overlayImageInstant(_umLastImg);
    var btn = document.getElementById('um-selesai');
    if (btn) btn.disabled = false;
  })
  .catch(function(err) {
    if (fillEl) fillEl.classList.remove('uploading');
    _setUMProgress(null, 0);  // hide progress row on error
    _umUploadDone = false;
    showToast('Upload gagal: ' + err.message);
    console.error('[upload modal]', err);
  });
}

// Called when user clicks Selesai — only reachable at 100%
function submitUploadModal() {
  if (!_umUploadDone || !_umLastImg) return;

  var img = _umLastImg;
  closeUploadModal();
  showToast('Citra berhasil diupload');

  loadFieldsFromAPI()
    .then(function(fields) {
      FIELDS = fields;
      return loadImagesFromAPI();
    })
    .then(function(images) {
      IMAGES = images;
      renderAllFields();
      renderImageMarkers();
      renderFieldImageOverlays();
      if (img.fieldId) {
        activateField(img.fieldId);
      }
    })
    .catch(function(err) {
      console.error('[upload] Refresh failed:', err);
    });
}

initApp();

// ====================================================
// STAGE B3 — Tampilkan info user yang login di header
// ====================================================
(function initUserInfo() {
  var user = getUser(); // dari auth.js
  if (!user) return;

  var nameEl = document.getElementById('user-name');
  var badgeEl = document.getElementById('user-role-badge');

  if (nameEl) {
    nameEl.textContent = user.full_name || user.username;
  }

  if (badgeEl) {
    var roleLabel = user.role === 'admin' ? 'Admin' : 'Petani';
    badgeEl.textContent = roleLabel;
    badgeEl.className = 'role-badge role-' + user.role;
  }
})();