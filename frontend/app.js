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
  broken:       'Rusak',
  no_data:      'Tanpa Data'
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
    areaHa:              f.area_ha,
    totalYield:          f.total_yield,
    healthCategory:      f.health_category,
    damagedAreaHa:       f.damaged_area_ha,
    effectiveAreaHa:     f.effective_area_ha,
    ndviClassification:  f.ndvi_classification || null,
    damageHotspots:      f.damage_hotspots || null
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
  if (typeof clearSubplotLayers === 'function') clearSubplotLayers();
  if (typeof clearDamageHotspots === 'function') clearDamageHotspots();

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
      // Semua petak mulai dalam keadaan "hide" saat dashboard pertama dibuka
      // — datanya tetap dimuat (ortho/citra tetap di-fetch di background),
      // cuma tidak ditampilkan sampai user klik "unhide" satu per satu.
      // Hanya berlaku untuk petak yang sudah ada sebelum sesi ini; petak
      // baru yang dibuat dalam sesi ini (upload/pen tool) tetap default
      // langsung terlihat.
      FIELDS.forEach(function(f) {
        if (!(f.id in _hiddenFieldIds)) _hiddenFieldIds[f.id] = true;
      });
      renderAllFields();
      // Setelah fields ter-render, load images
      return loadImagesFromAPI();
    })
    .then(function(images) {
      IMAGES = images;
      console.log('[initApp] Loaded', IMAGES.length, 'images from API');
      renderImageMarkers();
      renderFieldImageOverlays();
      loadOrthoMosaics();
    })
    .catch(function(err) {
      console.warn('[initApp] API fetch failed:', err);

      // Sesi habis (token expired/invalid) — jangan tampilkan dashboard kosong
      // yang menyesatkan, langsung minta login ulang.
      var msg = (err && err.message) || String(err);
      if (msg.indexOf('401') !== -1 || msg.indexOf('403') !== -1) {
        clearAuth();
        window.location.href = 'login.html';
        return;
      }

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
        showToast('Gagal memuat daftar petak: ' + msg);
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
  attributionControl: true,
  maxZoom: 23
}).setView([-7.258, 112.713], 14);

// Basemap: ESRI Satellite (satu-satunya basemap aktif untuk saat ini)
var satelliteLayer = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
  attribution: '© Esri, Maxar, Earthstar Geographics',
  maxNativeZoom: 19,
  maxZoom: 23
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
// Continuous NDVI ramp aligned with standard index breakpoints (0, 0.33, 0.66)
function ndviToColor(v) {
  if (v == null) return '#B5B5AE'; // no NDVI data (e.g. geometry-only Pen Tool mask) — neutral gray, not a fake reading
  if (v < 0)    return '#A32D2D'; // broken        (-1 – 0)
  if (v < 0.33) return '#EF9F27'; // less_healthy  (0 – 0.33)
  if (v < 0.66) return '#97C459'; // healthy       (0.33 – 0.66)
  return '#1D9E75';               // very_healthy  (0.66 – 1)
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
  // Jika field punya image overlay DAN sedang tidak di-eye-hide, polygon
  // hanya outline (tidak ada fill). Kalau di-eye-hide, overlay-nya opacity 0
  // jadi harus fallback ke fill normal — kalau tidak, petak akan terlihat
  // kosong/blank (bukan fill, bukan juga gambar).
  var eyeHidden = !!_hiddenFieldIds[field.id];
  var hasImage  = fieldsWithImages[field.id] && !eyeHidden;

  let fill, stroke;
  if (currentLayer === 'ndvi') {
    fill   = ndviToColor(field.avgNDVI);
    stroke = darken(fill);
  } else {
    // 'rgb': pakai warna pilihan user
    fill   = field.color;
    stroke = field.color;
  }

  var hasNdviOverlay = !!fieldNdviOverlays[field.id] && !eyeHidden;
  // Outline-only when THIS field's own ortho overlay is visible — scoped
  // per-field (not a map-wide flag), so one field's image showing doesn't
  // force every other field's polygon into outline-only too.
  var orthoCoversMap = typeof _fieldOrthoIsActive === 'function' && _fieldOrthoIsActive(field.id);
  var outlineOnly = (hasImage && currentLayer === 'rgb')
                 || (hasNdviOverlay && currentLayer === 'ndvi')
                 || orthoCoversMap;
  if (outlineOnly) {
    return {
      color:       'rgba(255,255,255,0.5)',
      weight:      active ? 2 : 0.5,
      opacity:     active ? 0.9 : 0.5,
      fillColor:   'transparent',
      fillOpacity: 0,
      dashArray:   active ? null : '3 5'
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
var EYE_OPEN_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
var EYE_CLOSED_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.94 10.94 0 0 1 12 20c-7 0-11-8-11-8a18.5 18.5 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';

function buildFieldItemHTML(field) {
  const statusClass = (field.status === 'ready' || field.status === 'pematangan')
    ? 'status-ready'
    : field.status === 'harvest'
      ? 'status-harvest'
      : 'status-growing';
  const shortName = field.name.replace('Petak ', '');
  const health    = field.healthCategory || 'healthy';
  const hidden    = !!_hiddenFieldIds[field.id];

  return '' +
    '<div class="field-item-body">' +
      '<div class="field-name">' +
        '<span class="field-dot" style="background:' + field.color + '"></span>' +
        '<span class="health-dot health-' + health + '" title="' + (HEALTH_LABEL[health] || '') + '"></span>' +
        shortName +
      '</div>' +
      '<div class="field-meta">' +
        '<span>' + field.areaHa.toFixed(2) + ' ha</span>' +
        '<span>NDVI ' + (field.avgNDVI != null ? field.avgNDVI.toFixed(2) : '–') + '</span>' +
      '</div>' +
      '<span class="field-status ' + statusClass + '">' + STATUS_LABEL[field.status] + '</span>' +
    '</div>' +
    '<button class="field-eye-btn' + (hidden ? ' is-hidden' : '') + '" onclick="toggleFieldVisibility(' + field.id + ', event)" title="' +
      (hidden ? 'Tampilkan petak di peta' : 'Sembunyikan petak dari peta') + '">' +
      (hidden ? EYE_CLOSED_SVG : EYE_OPEN_SVG) +
    '</button>';
}

// Show/hide a single petak's polygon on the map without affecting its data —
// lets the user isolate one masked plot by hiding the others, or hide the
// clutter of many overlapping plots drawn from the same big orthomosaic.
var _hiddenFieldIds = {};

function toggleFieldVisibility(fieldId, event) {
  if (event) event.stopPropagation(); // jangan trigger klik item (activateField)

  var poly = polygons[fieldId];
  if (!poly) return;

  var nowHidden = !_hiddenFieldIds[fieldId];
  _hiddenFieldIds[fieldId] = nowHidden;

  if (nowHidden) {
    map.removeLayer(poly);
  } else {
    poly.addTo(map);
  }

  // Petak yang dibuat dari upload foto drone individual (bukan ortomosaik
  // TIF) punya citra sendiri di fieldImageOverlays/fieldNdviOverlays — ini
  // sistem overlay terpisah dari _orthoSlots, jadi harus ditangani di sini
  // juga, bukan cuma lewat _syncOrthoOpacity().
  if (fieldImageOverlays[fieldId]) {
    fieldImageOverlays[fieldId].setOpacity((currentLayer === 'rgb' && !nowHidden) ? 0.92 : 0);
  }
  if (fieldNdviOverlays[fieldId]) {
    fieldNdviOverlays[fieldId].setOpacity((currentLayer === 'ndvi' && !nowHidden) ? 0.88 : 0);
  }

  // Kalau petak ini yang sedang aktif (detail panel terbuka), sembunyikan
  // juga area masking (Pen Tool) dan kotak "damage hotspot" miliknya —
  // "hide" harus benar-benar menyembunyikan semuanya, bukan cuma citra.
  if (activeId === fieldId) {
    Object.keys(_subplotLayers).forEach(function(sid) {
      var layer = _subplotLayers[sid];
      if (nowHidden) map.removeLayer(layer); else layer.addTo(map);
    });
    _hotspotLayers.forEach(function(layer) {
      if (nowHidden) map.removeLayer(layer); else layer.addTo(map);
    });
  }

  var item = document.querySelector('.field-item[data-id="' + fieldId + '"]');
  if (item) {
    item.classList.toggle('is-hidden', nowHidden);
    var btn = item.querySelector('.field-eye-btn');
    if (btn) {
      btn.classList.toggle('is-hidden', nowHidden);
      btn.innerHTML = nowHidden ? EYE_CLOSED_SVG : EYE_OPEN_SVG;
      btn.title = nowHidden ? 'Tampilkan petak di peta' : 'Sembunyikan petak dari peta';
    }
  }

  // Kalau petak ini juga sedang tampil sebagai ortomosaik RGB/NDVI di peta,
  // sembunyikan/tampilkan gambar itu juga — bukan cuma outline poligonnya.
  if (typeof _syncOrthoOpacity === 'function') _syncOrthoOpacity();
  if (typeof _repaintPolygons === 'function') _repaintPolygons();
  if (!nowHidden && currentLayer === 'ndvi') ensureSyntheticNdviLayers();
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

  loadSubplotsForField(id); // Pen Tool: tampilkan area masking milik petak ini
  renderDamageHotspots(field); // kotak kecil di lokasi piksel "Rusak" (nyata, hasil analisis pixel-by-pixel)

  // ---- Tampilkan popup-panel ----
  document.getElementById('popup-panel').style.display = 'block';
  document.getElementById('detail-name').textContent = field.name;

  // Info read-only
  var areaM2 = field.areaHa * 10000;
  document.getElementById('d-area').textContent =
    areaM2.toFixed(0) + ' m² (' + field.areaHa.toFixed(4) + ' ha)';

  // Luasan Rusak & Efektif
  // Luasan Rusak (%) = (Area_Rusak / Area_Total) × 100  → = damagePercent
  // Luasan Efektif (ha) = Area_Total - Area_Rusak
  var dmgPct    = field.damagePercent != null ? field.damagePercent : 0;
  var areaRusak = field.damagedAreaHa   != null ? field.damagedAreaHa   : field.areaHa * (dmgPct / 100);
  var areaEfektif = field.effectiveAreaHa != null ? field.effectiveAreaHa : field.areaHa - areaRusak;
  document.getElementById('d-area-rusak').textContent =
    dmgPct.toFixed(2) + '% (' + areaRusak.toFixed(4) + ' ha)';
  document.getElementById('d-area-efektif').textContent =
    areaEfektif.toFixed(4) + ' ha';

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

  // NDVI Classification — persentase (%) dan luasan per kelas (ha)
  // Prioritas: field.ndviClassification (auto-clip ortho, backend) → fallback ke
  // Image.ndviClasses (workflow foto drone lama)
  var areaHa   = field.areaHa || 0;
  var classes  = ['non_veg', 'sparse', 'moderate', 'dense'];
  var elIds    = ['nc-non-veg', 'nc-sparse', 'nc-moderate', 'nc-dense'];
  var ncSource = null; // { key: {pct, ha} } normalized

  if (field.ndviClassification) {
    ncSource = field.ndviClassification;
  } else {
    var fieldImg = IMAGES.find(function(im) { return im.fieldId === id && im.ndviClasses; });
    if (fieldImg && fieldImg.ndviClasses) {
      var nc = fieldImg.ndviClasses;
      ncSource = {};
      classes.forEach(function(key) {
        var pct = nc[key];
        ncSource[key] = {
          pct: pct,
          ha: nc[key + '_ha'] != null ? nc[key + '_ha'] : (pct != null ? pct / 100 * areaHa : null)
        };
      });
    }
  }

  classes.forEach(function(key, i) {
    var entry = ncSource ? ncSource[key] : null;
    var pct   = entry ? entry.pct : null;
    var haVal = entry ? entry.ha  : null;
    document.getElementById(elIds[i]).textContent         = pct   != null ? pct.toFixed(2)   + '%'  : '–';
    document.getElementById(elIds[i] + '-ha').textContent = haVal != null ? haVal.toFixed(4) + ' ha' : '–';
  });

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
    '<tr><td style="color:#888;padding:2px 0">Luas Total</td><td style="text-align:right;font-weight:500;color:#111">' + field.areaHa.toFixed(4) + ' ha</td></tr>' +
    (function() {
      var dmg = field.damagePercent != null ? field.damagePercent : 0;
      var rusak   = field.areaHa * (dmg / 100);
      var efektif = field.areaHa - rusak;
      return '<tr><td style="color:#888;padding:2px 0">Luas Rusak</td><td style="text-align:right;font-weight:500;color:#c0392b">' + dmg.toFixed(2) + '% (' + rusak.toFixed(4) + ' ha)</td></tr>' +
             '<tr><td style="color:#888;padding:2px 0">Luas Efektif</td><td style="text-align:right;font-weight:500;color:#1565c0">' + efektif.toFixed(4) + ' ha</td></tr>';
    })() +
    '<tr><td style="color:#888;padding:2px 0">Tanaman</td><td style="text-align:right;font-weight:500;color:#111">' + (CROP_LABEL[field.cropType] || field.cropType) + '</td></tr>' +
    '<tr><td style="color:#888;padding:2px 0">Varietas</td><td style="text-align:right;font-weight:500;color:#111">' + field.variety + '</td></tr>' +
    '<tr><td style="color:#888;padding:2px 0">Rata-rata NDVI</td><td style="text-align:right;font-weight:500;color:#111">' + (field.avgNDVI != null ? field.avgNDVI.toFixed(2) : '–') + '</td></tr>' +
    '<tr><td style="color:#888;padding:2px 0">Klasifikasi Lahan</td><td style="text-align:right"><span class="' + healthCls + '">' + healthLabel + '</span></td></tr>' +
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
  if (!_orthoIsActive()) poly.openPopup();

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

  // Tampilkan/sembunyikan image overlays sesuai layer (kecuali petak yang
  // sedang di-eye-hide — itu harus tetap tersembunyi walau layer di-toggle)
  Object.keys(fieldImageOverlays).forEach(function(id) {
    var hidden = !!_hiddenFieldIds[id];
    fieldImageOverlays[id].setOpacity((layer === 'rgb' && !hidden) ? 0.92 : 0);
  });
  Object.keys(fieldNdviOverlays).forEach(function(id) {
    var hidden = !!_hiddenFieldIds[id];
    fieldNdviOverlays[id].setOpacity((layer === 'ndvi' && !hidden) ? 0.88 : 0);
  });

  // repaint semua polygon dengan style baru
  FIELDS.forEach(function(f) {
    const poly = polygons[f.id];
    if (poly) poly.setStyle(getStyle(f, f.id === activeId));
  });

  // sync ortho overlay opacity to match the new layer
  _syncOrthoOpacity();

  // update legend
  rebuildLegend();

  // Show / hide model toggle
  var modelToggle = document.getElementById('ndvi-model-toggle');
  if (modelToggle) modelToggle.classList.toggle('visible', layer === 'ndvi');

  // RGB-only captures do not have an NDVI overlay yet. Generate it lazily
  // when the user explicitly asks for NDVI mode, then keep it cached by the
  // backend under the source image's stable filename for future reloads.
  if (layer === 'ndvi') ensureSyntheticNdviLayers();
}

var currentNdviModel = 'pix2pix';  // 'pix2pix' | 'cyclegan'
var _syntheticNdviCache = {};       // `${imgId}:${model}` → colormap_url
var _syntheticNdviPending = {};     // `${imgId}:${model}` → Promise
var _syntheticNdviBatch = null;

function _setSyntheticNdviBusy(busy) {
  var btn = document.querySelector('#layer-toggle button[data-layer="ndvi"]');
  if (!btn) return;
  btn.classList.toggle('is-generating', busy);
  btn.textContent = busy ? 'NDVIâ€¦' : 'NDVI';
}

function setNdviModel(model) {
  if (model !== 'pix2pix' && model !== 'cyclegan') return;
  if (model === currentNdviModel) return;
  currentNdviModel = model;

  // Update button states
  document.querySelectorAll('#ndvi-model-toggle button').forEach(function(btn) {
    btn.classList.toggle('active', btn.dataset.model === model);
  });

  // Cancel any in-progress batch
  _syntheticNdviBatch = null;

  // For each image: if a cached result exists for the new model, apply it
  // immediately; otherwise clear ndviImageUrl so generation fires again.
  var regenNeeded = false;
  IMAGES.forEach(function(img) {
    if (img._hasRealNdvi) return;  // real sensor NDVI — don't touch
    var cacheKey = img.id + ':' + model;
    if (_syntheticNdviCache[cacheKey]) {
      img.ndviImageUrl = _syntheticNdviCache[cacheKey];
      overlayImageOnField(img);
    } else {
      img.ndviImageUrl = null;
      // Remove stale NDVI overlay for this field so it gets recreated
      if (img.fieldId && fieldNdviOverlays[img.fieldId]) {
        if (typeof map !== 'undefined') map.removeLayer(fieldNdviOverlays[img.fieldId]);
        delete fieldNdviOverlays[img.fieldId];
      }
      regenNeeded = true;
    }
  });

  var label = model === 'cyclegan' ? 'CycleGAN (ResNet-9)' : 'Pix2Pix (U-Net)';
  showToast('Model NDVI: ' + label);

  if (currentLayer === 'ndvi' && regenNeeded) ensureSyntheticNdviLayers();
}

function _applySyntheticNdviResult(img, data) {
  img.ndviImageUrl = data.colormap_url;
  img.ndviClasses = data.ndvi_classes || null;

  var field = FIELDS.find(function(item) { return item.id === img.fieldId; });
  var stats = data.ndvi_stats || {};
  if (field && stats.mean != null) {
    field.avgNDVI = stats.mean;
    field.healthCategory = deriveHealth(stats.mean);
    var stored = data.ndvi_classes || {};
    var areaHa = field.areaHa || 0;
    field.damagePercent = stored.non_veg != null ? stored.non_veg : field.damagePercent;
    field.ndviClassification = {};
    ['non_veg', 'sparse', 'moderate', 'dense'].forEach(function(key) {
      var pct = stored[key];
      field.ndviClassification[key] = {
        pct: pct,
        ha: stored[key + '_ha'] != null ? stored[key + '_ha'] : (pct != null ? pct / 100 * areaHa : null)
      };
    });
  }

  // Reuse the exact field bounds/yaw path used by persisted image overlays.
  overlayImageOnField(img);
  if (field && polygons[field.id]) polygons[field.id].setStyle(getStyle(field, field.id === activeId));
  if (field && activeId === field.id) activateField(field.id);
}

function _generateSyntheticNdvi(img) {
  var model = currentNdviModel;
  var cacheKey = img.id + ':' + model;

  // Serve from in-memory cache (avoids re-inference when switching back)
  if (_syntheticNdviCache[cacheKey]) {
    img.ndviImageUrl = _syntheticNdviCache[cacheKey];
    overlayImageOnField(img);
    return Promise.resolve({ colormap_url: _syntheticNdviCache[cacheKey] });
  }

  if (_syntheticNdviPending[cacheKey]) return _syntheticNdviPending[cacheKey];

  var token = getToken();
  if (!token) return Promise.reject(new Error('Sesi habis, silakan login ulang'));

  var endpoint = model === 'cyclegan'
    ? '/api/cyclegan-ndvi/analyze'
    : '/api/synthetic-ndvi/analyze';

  var formData = new FormData();
  formData.append('source_image_id', img.id);
  if (img.fieldId != null) formData.append('field_id', img.fieldId);
  if (img.latitude != null) formData.append('latitude', img.latitude);
  if (img.longitude != null) formData.append('longitude', img.longitude);
  if (img.flightAltitude != null) formData.append('altitude_m', img.flightAltitude);
  if (img.gimbalYaw != null) formData.append('gimbal_yaw', img.gimbalYaw);

  var request = fetch(FIELDS_API_BASE + endpoint, {
    method: 'POST',
    headers: { 'Authorization': 'Bearer ' + token },
    body: formData
  })
  .then(function(res) {
    if (res.ok) return res.json();
    return res.json().catch(function() { return {}; }).then(function(body) {
      throw new Error(body.detail || ('NDVI ' + model + ' gagal: HTTP ' + res.status));
    });
  })
  .then(function(data) {
    _syntheticNdviCache[cacheKey] = data.colormap_url;
    _applySyntheticNdviResult(img, data);
    return data;
  })
  .finally(function() {
    delete _syntheticNdviPending[cacheKey];
  });

  _syntheticNdviPending[cacheKey] = request;
  return request;
}

function ensureSyntheticNdviLayers() {
  if (_syntheticNdviBatch) return _syntheticNdviBatch;

  var seenFields = {};
  var candidates = IMAGES.filter(function(img) {
    if (!img.fieldId || _hiddenFieldIds[img.fieldId]) return false;
    if (seenFields[img.fieldId]) return false;
    // Skip if this field already has a real orthomosaic NDVI layer
    if (typeof _orthoSlots !== 'undefined' && _orthoSlots[img.fieldId + ':ndvi']) return false;
    // Skip if already have a cached result for current model
    if (_syntheticNdviCache[img.id + ':' + currentNdviModel]) return false;
    // Skip if already has a real sensor NDVI (not synthetic)
    if (img._hasRealNdvi) return false;
    seenFields[img.fieldId] = true;
    return true;
  });
  if (!candidates.length) return Promise.resolve([]);

  _setSyntheticNdviBusy(true);
  // Run one at a time, not Promise.all: the backend does CPU-only GAN
  // inference on a 2-core machine, so concurrent requests just contend
  // for the same cores instead of finishing faster. Sequential also lets
  // us show real "n/total" progress instead of one opaque toast.
  var results = [];
  _syntheticNdviBatch = candidates.reduce(function(chain, img, index) {
    return chain.then(function() {
      showToast('Membuat NDVI sintetis (' + (index + 1) + '/' + candidates.length + ')â€¦');
      return _generateSyntheticNdvi(img).then(function() {
        results.push({ ok: true });
      }).catch(function(error) {
        console.error('[synthetic NDVI] image', img.id, error);
        results.push({ ok: false, error: error });
      });
    });
  }, Promise.resolve())
  .then(function() {
    var successes = results.filter(function(result) { return result.ok; }).length;
    var failures = results.length - successes;
    if (successes) showToast(successes + ' layer NDVI sintetis berhasil dibuat');
    if (failures) showToast(failures + ' layer NDVI gagal dibuat â€” lihat console');
    return results;
  })
  .finally(function() {
    _syntheticNdviBatch = null;
    _setSyntheticNdviBusy(false);
  });
  return _syntheticNdviBatch;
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
var drawTarget = 'field';     // 'field' (Data Petak Baru modal) | 'subplot' (Pen Tool)
var _penFieldId = null;       // field id being masked when drawTarget === 'subplot'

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
      setDrawBarText('Klik titik ' + (n + 1) + ' dari 4 sudut ' + (drawTarget === 'field' ? 'sawah' : 'area'));
    } else {
      setDrawBarText(
        drawTarget === 'subplot' ? '4 titik selesai — beri nama area' :
        drawTarget === 'measure' ? '4 titik selesai — menghitung luas...' :
        '4 titik selesai — silakan isi data petak'
      );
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

// Make every field polygon + subplot overlay click-through (or restore it).
// Without this, a click meant to place a draw point instead hits the
// polygon underneath — since polygons/subplots render in the same Leaflet
// pane as the ortho image, an SVG path with fillOpacity 0 still intercepts
// pointer events unless pointer-events is explicitly disabled — and the
// polygon's own click handler then opens its info popup instead of the
// click reaching the draw handler.
function _setPolygonsInteractive(enabled) {
  var pe = enabled ? '' : 'none';
  Object.keys(polygons).forEach(function(id) {
    var poly = polygons[id];
    if (poly && poly._path) poly._path.style.pointerEvents = pe;
  });
  Object.keys(_subplotLayers).forEach(function(id) {
    var poly = _subplotLayers[id];
    if (poly && poly._path) poly._path.style.pointerEvents = pe;
  });
}

function startDrawing(target, penFieldId) {
  if (drawing) return;
  drawing = true;
  drawTarget = target || 'field';
  _penFieldId = penFieldId || null;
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
  _setPolygonsInteractive(false); // biarkan klik tembus ke peta, bukan ke popup petak
  updateDrawBarUI();
  showToast(drawTarget === 'subplot'
    ? 'Pen Tool: klik titik-titik area yang ingin di-mask, atau ganti ke "Bebas"'
    : drawTarget === 'measure'
      ? 'Ukur Luas: klik titik-titik area yang ingin diukur, atau ganti ke "Bebas"'
      : 'Mode gambar: klik 4 sudut, atau ganti ke "Bebas" untuk bentuk tidak beraturan');
}

// ---- Ukur Luas (standalone, Google-Maps-style area measurement) ----
// Fully client-side: no field, no backend call, no persistence — draw a
// shape anywhere on the map and see its real area/perimeter, distinct from
// Area Masking (Pen Tool) which is field-scoped and NDVI-aware.
var _measureLayer = null;

function toggleMeasureTool() {
  if (drawing && drawTarget === 'measure') {
    cancelDrawing();
    return;
  }
  if (drawing) return; // another draw session (field/pen tool) already active
  clearMeasurement();
  startDrawing('measure');
  var btn = document.getElementById('measure-tool-btn');
  if (btn) btn.classList.add('active');
}

function clearMeasurement() {
  if (_measureLayer) {
    map.removeLayer(_measureLayer);
    _measureLayer = null;
  }
  var card = document.getElementById('measure-result');
  if (card) card.classList.remove('visible');
}

function _haversineMeters(a, b) {
  var R = 6371000;
  var lat1 = a[0] * Math.PI / 180, lat2 = b[0] * Math.PI / 180;
  var dLat = (b[0] - a[0]) * Math.PI / 180;
  var dLng = (b[1] - a[1]) * Math.PI / 180;
  var h = Math.sin(dLat/2)*Math.sin(dLat/2) + Math.cos(lat1)*Math.cos(lat2)*Math.sin(dLng/2)*Math.sin(dLng/2);
  return R * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1-h));
}

function finishMeasurement(coords) {
  clearMeasurement();

  var areaHa = calcAreaHa(coords);
  var areaM2 = areaHa * 10000;
  var perimeterM = 0;
  for (var i = 0; i < coords.length; i++) {
    perimeterM += _haversineMeters(coords[i], coords[(i + 1) % coords.length]);
  }

  _measureLayer = L.polygon(coords, {
    color: '#1565c0', weight: 2, fillColor: '#1565c0', fillOpacity: 0.22, dashArray: '5 4', zIndex: 600
  }).addTo(map);

  var areaText = areaHa < 1
    ? areaM2.toFixed(0) + ' m² (' + areaHa.toFixed(4) + ' ha)'
    : areaHa.toFixed(2) + ' ha';
  var perimeterText = perimeterM < 1000
    ? perimeterM.toFixed(0) + ' m'
    : (perimeterM / 1000).toFixed(2) + ' km';

  var textEl = document.getElementById('measure-result-text');
  if (textEl) textEl.textContent = 'Luas ' + areaText + ' · Keliling ' + perimeterText;
  var card = document.getElementById('measure-result');
  if (card) card.classList.add('visible');

  cancelDrawing();
}

// Pen Tool — draw a sub-region inside `fieldId`, clipped against its NDVI ortho.
// Step 1: ask for a name FIRST (dedicated modal), then enter draw mode.
var _pendingPenFieldId = null;
var _pendingSubplotName = '';

function startPenTool(fieldId) {
  if (!fieldId) return;
  _pendingPenFieldId = fieldId;
  var input = document.getElementById('subplot-name-input');
  if (input) input.value = '';
  var errEl = document.getElementById('subplot-name-error');
  if (errEl) errEl.classList.remove('visible');
  var confirmBtn = document.getElementById('subplot-name-confirm');
  if (confirmBtn) confirmBtn.disabled = true;
  var overlay = document.getElementById('subplot-name-modal-overlay');
  if (overlay) overlay.classList.add('open');
  if (input) setTimeout(function() { input.focus(); }, 50);
}

// Live-enable/disable "Lanjut Menggambar" as the user types
function _onSubplotNameInput() {
  var input = document.getElementById('subplot-name-input');
  var confirmBtn = document.getElementById('subplot-name-confirm');
  var errEl = document.getElementById('subplot-name-error');
  var hasValue = !!(input && input.value.trim());
  if (confirmBtn) confirmBtn.disabled = !hasValue;
  if (hasValue && errEl) errEl.classList.remove('visible');
}

function cancelSubplotNamePrompt() {
  var overlay = document.getElementById('subplot-name-modal-overlay');
  if (overlay) overlay.classList.remove('open');
  _pendingPenFieldId = null;
}

function confirmSubplotNamePrompt() {
  var input = document.getElementById('subplot-name-input');
  var name  = input ? input.value.trim() : '';

  // Hard guard even though the button is disabled when empty — never let an
  // accidental/leftover click start a drawing session with no name set.
  if (!name) {
    var errEl = document.getElementById('subplot-name-error');
    if (errEl) errEl.classList.add('visible');
    if (input) input.focus();
    return;
  }

  _pendingSubplotName = name;
  var fieldId = _pendingPenFieldId;
  var overlay = document.getElementById('subplot-name-modal-overlay');
  if (overlay) overlay.classList.remove('open');
  if (!fieldId) return;

  // If this field has an NDVI ortho, drawing should happen on top of it (the
  // raster the mask will actually be clipped against) — not the bare
  // satellite basemap. If it doesn't (no orthomosaic, no single-capture NDVI,
  // or masking directly on the base map), Pen Tool still works: it just
  // measures the drawn shape's real area, like Google Maps' "ukur luas",
  // with no NDVI stats attached.
  var ndviSlot = _orthoSlots[fieldId + ':ndvi'];
  if (ndviSlot) {
    if (currentLayer !== 'ndvi') setLayer('ndvi');
    // Images default to hidden — force this field visible so the user is
    // actually looking at the image they're about to draw on top of.
    if (_hiddenFieldIds[fieldId]) {
      _hiddenFieldIds[fieldId] = false;
      _syncOrthoOpacity();
      _repaintPolygons();
      var item = document.querySelector('.field-item[data-id="' + fieldId + '"]');
      if (item) {
        item.classList.remove('is-hidden');
        var btn = item.querySelector('.field-eye-btn');
        if (btn) { btn.classList.remove('is-hidden'); btn.innerHTML = EYE_OPEN_SVG; btn.title = 'Sembunyikan petak dari peta'; }
      }
    }
    // Re-center on the actual NDVI raster's bounds so the user is guaranteed
    // to be looking at (and drawing on) the real image, not wherever the map
    // happened to be scrolled to.
    try {
      map.flyToBounds(ndviSlot.overlay.getBounds(), { padding: [40, 40], duration: 0.6 });
    } catch(e) {}
  } else {
    showToast('Petak ini belum punya citra NDVI — hanya mengukur luas area (tanpa data NDVI)');
    var poly = polygons[fieldId];
    if (poly) {
      try { map.flyToBounds(poly.getBounds(), { padding: [40, 40], duration: 0.6 }); } catch(e) {}
    }
  }

  startDrawing('subplot', fieldId);
}

function cancelDrawing() {
  drawing = false;
  drawTarget = 'field';
  _penFieldId = null;
  drawClicks = [];
  drawMarkers.forEach(function(m) { map.removeLayer(m); });
  drawMarkers = [];
  if (drawPreview) { map.removeLayer(drawPreview); drawPreview = null; }
  document.body.classList.remove('drawing');
  document.getElementById('draw-bar').classList.remove('active');
  _setPolygonsInteractive(true); // kembalikan popup/klik petak seperti semula
  const finishBtn = document.getElementById('btn-finish-draw');
  if (finishBtn) finishBtn.classList.remove('visible');
  var measureBtn = document.getElementById('measure-tool-btn');
  if (measureBtn) measureBtn.classList.remove('active');
}

// Selesai gambar bebas (dipanggil dari tombol "Selesai")
function finishFreeDraw() {
  if (!drawing || drawMode !== 'free') return;
  if (drawClicks.length < 3) {
    showToast('Butuh minimal 3 titik untuk menyelesaikan');
    return;
  }
  if (drawTarget === 'subplot') {
    finishSubplotDraw(drawClicks);
  } else if (drawTarget === 'measure') {
    finishMeasurement(drawClicks);
  } else {
    setDrawBarText(drawClicks.length + ' titik selesai — silakan isi data petak');
    openModalWithCoords(drawClicks);
  }
}

// Klik peta saat mode gambar aktif
map.on('click', function(e) {
  if (!drawing) return;

  // corner4: hard limit 4 klik
  if (drawMode === 'corner4' && drawClicks.length >= 4) return;

  // free mode: klik dekat titik pertama → tutup & selesaikan polygon
  // (dibandingkan dalam screen-space pixel, bukan jarak geografis, supaya
  // toleransinya konsisten di semua level zoom)
  if (drawMode === 'free' && drawClicks.length >= 3) {
    var firstPt = map.latLngToContainerPoint(L.latLng(drawClicks[0][0], drawClicks[0][1]));
    var clickPt = map.latLngToContainerPoint(e.latlng);
    if (firstPt.distanceTo(clickPt) <= 14) {
      finishFreeDraw();
      return;
    }
  }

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
    var previewColor = drawTarget === 'subplot' ? '#00BFFF' : drawTarget === 'measure' ? '#1565c0' : selectedColor;
    drawPreview = L.polygon(drawClicks, {
      color: previewColor,
      weight: 2,
      fillColor: previewColor,
      fillOpacity: 0.3,
      dashArray: '4 4'
    }).addTo(map);
  }

  updateDrawBarUI();

  // corner4: auto-finish saat titik ke-4
  if (drawMode === 'corner4' && drawClicks.length === 4) {
    if (drawTarget === 'subplot') {
      finishSubplotDraw(drawClicks);
    } else if (drawTarget === 'measure') {
      finishMeasurement(drawClicks);
    } else {
      openModalWithCoords(drawClicks);
    }
  }
});

// ====================================================
// PEN TOOL — sub-plot masking (clip drawn area against field's NDVI ortho)
// ====================================================

var _subplotsByField = {}; // fieldId -> [subplot, ...]
var _subplotLayers   = {}; // subplotId -> L.polygon

// Nama area sudah diambil di awal (sebelum menggambar) lewat modal
// "Nama Area Masking" — di sini tinggal simpan hasilnya.
function finishSubplotDraw(coords) {
  var fieldId = _penFieldId;
  var label   = _pendingSubplotName;
  cancelDrawing();
  submitSubplot(fieldId, label, coords);
}

function submitSubplot(fieldId, plotLabel, coords) {
  var token = getToken();
  if (!token) { showToast('Sesi habis, silakan login ulang'); return; }

  showToast('Menghitung NDVI area masking…');
  fetch(FIELDS_API_BASE + '/api/fields/' + fieldId + '/subplots', {
    method: 'POST',
    headers: { 'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: JSON.stringify({ plot_id: plotLabel || null, coords: coords })
  })
  .then(function(r) {
    if (!r.ok) return r.text().then(function(t) { throw new Error(t); });
    return r.json();
  })
  .then(function(subplot) {
    showToast('Area "' + subplot.plot_id + '" tersimpan & ditambahkan ke Daftar Petak');
    _subplotsByField[fieldId] = _subplotsByField[fieldId] || [];
    _subplotsByField[fieldId].push(subplot);
    renderSubplotLayer(subplot);
    if (activeId === fieldId) renderSubplotList(fieldId);

    // Setiap area masking otomatis jadi entri "Daftar Petak" tersendiri —
    // refresh daftar supaya langsung muncul di sidebar tanpa reload halaman.
    if (subplot.derived_field_id) {
      loadFieldsFromAPI().then(function(fields) {
        FIELDS = fields;
        renderAllFields();
        // renderAllFields() mereset panel detail — buka lagi petak sumbernya
        // supaya konteks pen tool yang sedang dikerjakan user tidak hilang.
        if (polygons[fieldId]) activateField(fieldId);
      });
    }
  })
  .catch(function(e) {
    var msg = 'Gagal menyimpan area masking';
    try { msg = JSON.parse(e.message).detail || msg; } catch(_) {}
    showToast(msg);
  });
}

function renderSubplotLayer(subplot) {
  if (_subplotLayers[subplot.id]) {
    map.removeLayer(_subplotLayers[subplot.id]);
  }
  var poly = L.polygon(subplot.coords, {
    color: '#00BFFF',
    weight: 2,
    fillColor: '#00BFFF',
    fillOpacity: 0.28,
    dashArray: '4 4'
  }).addTo(map);
  poly.bindTooltip(subplot.plot_id, { direction: 'center' });
  _subplotLayers[subplot.id] = poly;
}

function clearSubplotLayers() {
  Object.keys(_subplotLayers).forEach(function(id) {
    map.removeLayer(_subplotLayers[id]);
  });
  _subplotLayers = {};
}

// ---- Damage hotspots: real connected-component "Rusak" clusters ----
// Small red boxes marking where NDVI <= 0.00 pixels actually form contiguous
// patches inside a petak — computed server-side from real pixel data
// (scipy connected-component labeling), not simulated.
var _hotspotLayers = [];

function clearDamageHotspots() {
  _hotspotLayers.forEach(function(layer) { map.removeLayer(layer); });
  _hotspotLayers = [];
}

var _hotspotIcon = L.divIcon({
  className: '',
  html: '<div class="damage-hotspot-box"></div>',
  iconSize: [16, 16],
  iconAnchor: [8, 8]
});

function renderDamageHotspots(field) {
  clearDamageHotspots();
  var hotspots = field && field.damageHotspots;
  if (!hotspots || hotspots.length === 0) return;

  hotspots.forEach(function(h) {
    // Real clusters are often only a few pixels — a few centimeters on the
    // ground — so a true-to-scale rectangle would be sub-pixel and
    // invisible at any normal map zoom. Draw the real footprint (visible
    // once zoomed in close) PLUS a fixed-size marker at its centroid
    // (always visible regardless of zoom) so the location is never hidden.
    var rect = L.rectangle(
      [[h.south, h.west], [h.north, h.east]],
      { color: '#d7191c', weight: 1, fillColor: '#d7191c', fillOpacity: 0.7, zIndex: 500 }
    ).addTo(map);
    _hotspotLayers.push(rect);

    var centerLat = (h.south + h.north) / 2;
    var centerLng = (h.west + h.east) / 2;
    var marker = L.marker([centerLat, centerLng], { icon: _hotspotIcon, zIndexOffset: 1000 }).addTo(map);
    marker.bindTooltip(h.pixel_count + ' piksel rusak', { direction: 'top' });
    _hotspotLayers.push(marker);
  });
}

// Load + render sub-plots for one field (called when its detail panel opens)
function loadSubplotsForField(fieldId) {
  var token = getToken();
  if (!token) return;
  clearSubplotLayers();

  fetch(FIELDS_API_BASE + '/api/fields/' + fieldId + '/subplots', {
    headers: { 'Authorization': 'Bearer ' + token }
  })
  .then(function(r) { return r.ok ? r.json() : []; })
  .then(function(subplots) {
    _subplotsByField[fieldId] = subplots;
    subplots.forEach(renderSubplotLayer);
    renderSubplotList(fieldId);
  })
  .catch(function(err) { console.warn('[subplot] load failed:', err); });
}

function renderSubplotList(fieldId) {
  var listEl = document.getElementById('subplot-list');
  if (!listEl) return;
  var subplots = _subplotsByField[fieldId] || [];

  if (subplots.length === 0) {
    listEl.innerHTML = '<div class="subplot-empty">Belum ada area masking</div>';
    return;
  }

  listEl.innerHTML = subplots.map(function(s) {
    var ndvi = s.avg_ndvi != null ? s.avg_ndvi.toFixed(2) : '–';
    var dmg  = s.damage_percent != null ? s.damage_percent.toFixed(1) + '%' : '–';
    var jumpLink = s.derived_field_id
      ? '<span class="subplot-jump" onclick="activateField(' + s.derived_field_id + ')" title="Buka sebagai petak">→ Daftar Petak</span>'
      : '';
    return '<div class="subplot-row" data-id="' + s.id + '">' +
      '<div class="subplot-row-main">' +
        '<span class="subplot-name">' + s.plot_id + '</span>' +
        '<span class="subplot-meta">' + s.area_ha.toFixed(4) + ' ha · NDVI ' + ndvi + ' · Rusak ' + dmg + '</span>' +
        jumpLink +
      '</div>' +
      '<button class="subplot-del-btn" onclick="deleteSubplot(' + s.id + ',' + fieldId + ')" title="Hapus area">✕</button>' +
    '</div>';
  }).join('');
}

function deleteSubplot(subplotId, fieldId) {
  var token = getToken();
  if (!token) return;
  fetch(FIELDS_API_BASE + '/api/subplots/' + subplotId, {
    method: 'DELETE',
    headers: { 'Authorization': 'Bearer ' + token }
  })
  .then(function(r) {
    if (!r.ok && r.status !== 204) throw new Error('delete failed');
    if (_subplotLayers[subplotId]) {
      map.removeLayer(_subplotLayers[subplotId]);
      delete _subplotLayers[subplotId];
    }
    var removed = (_subplotsByField[fieldId] || []).find(function(s) { return s.id === subplotId; });
    _subplotsByField[fieldId] = (_subplotsByField[fieldId] || []).filter(function(s) { return s.id !== subplotId; });
    renderSubplotList(fieldId);
    showToast('Area masking dihapus');

    // Menghapus subplot juga menghapus petak turunannya di backend — refresh
    // daftar petak supaya entri itu ikut hilang dari sidebar.
    if (removed && removed.derived_field_id) {
      loadFieldsFromAPI().then(function(fields) {
        FIELDS = fields;
        renderAllFields();
        if (polygons[fieldId]) activateField(fieldId);
      });
    }
  })
  .catch(function(err) {
    console.warn('[subplot] delete failed:', err);
    showToast('Gagal menghapus area masking');
  });
}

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
  const poly = L.polygon(field.coords, getStyle(field, false));
  polygons[field.id] = poly;
  if (!_hiddenFieldIds[field.id]) poly.addTo(map); // hormati state sembunyikan dari sesi sebelumnya
  poly.bindPopup(makePopupHTML(field), { offset: [0, -4] });

  poly.on('click', function() {
    if (drawing) return; // saat menggambar, jangan aktifkan petak lain
    activateField(field.id);
    if (!_orthoIsActive()) poly.openPopup();
  });
  poly.on('mouseover', function() {
    if (activeId !== field.id) poly.setStyle({ fillOpacity: 0.44 });
  });
  poly.on('mouseout', function() {
    if (activeId !== field.id) poly.setStyle(getStyle(field, false));
  });

  const item = document.createElement('div');
  item.className  = 'field-item' + (_hiddenFieldIds[field.id] ? ' is-hidden' : '');
  item.dataset.id = field.id;
  item.innerHTML  = buildFieldItemHTML(field);

  item.addEventListener('click', function() {
    activateField(field.id);
    map.fitBounds(poly.getBounds(), { padding: [40, 40] });
    if (!_orthoIsActive()) poly.openPopup();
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
    loadOrthoMosaics(); // petak ini mungkin punya ortomosaik — refresh biar overlay lama hilang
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
  var ndviUrl = img.ndvi_image_url || null;
  var mapped = {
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
    ndviImageUrl:     ndviUrl,
    ndviClasses:      img.ndvi_classes || null,
    createdAt:        img.created_at,
    // True only for real-sensor NDVI (uploaded .tif NDVI file), not AI-generated.
    // AI-generated files always end in '_ndvi.' or '_cyclegan_ndvi.' in the URL.
    _hasRealNdvi: !!(ndviUrl) &&
                  !ndviUrl.includes('_ndvi.') &&
                  !ndviUrl.includes('_cyclegan_ndvi.'),
  };
  // Pre-populate model caches so switching back restores saved results instantly.
  if (ndviUrl) {
    if (ndviUrl.includes('_cyclegan_ndvi.')) {
      _syntheticNdviCache[img.id + ':cyclegan'] = ndviUrl;
    } else if (ndviUrl.includes('_ndvi.')) {
      _syntheticNdviCache[img.id + ':pix2pix'] = ndviUrl;
    }
  }
  return mapped;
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
    html += row('Rata-rata NDVI', field.avgNDVI != null ? field.avgNDVI.toFixed(2) : '–');
    html += row('Klasifikasi Lahan', HEALTH_LABEL[field.healthCategory] || '–');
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
  if (currentLayer === 'ndvi') ensureSyntheticNdviLayers();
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
    var eyeHidden = !!_hiddenFieldIds[fieldId];
    var opacity = isNdvi ? (currentLayer === 'ndvi' && !eyeHidden ? 0.88 : 0) : (currentLayer === 'rgb' && !eyeHidden ? 0.92 : 0);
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
      var eyeHidden = !!_hiddenFieldIds[fieldId];
      var opacity = isNdvi ? (currentLayer === 'ndvi' && !eyeHidden ? 0.88 : 0) : (currentLayer === 'rgb' && !eyeHidden ? 0.92 : 0);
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
var _umLastFieldId = null;    // id of field created/linked during this upload session
var _ufpMinimized  = false;   // floating panel minimized state
var _ufpHideTimer  = null;    // timeout ID for auto-hiding the float panel

function openUploadModal() {
  document.getElementById('um-name').value   = '';
  document.getElementById('um-farmer').value = '';
  document.getElementById('um-rgb-file').value  = '';
  document.getElementById('um-ndvi-file').value = '';
  _umRGBFile     = null;
  _umNDVIFile    = null;
  _umUploadDone  = false;
  _umLastImg     = null;
  _umLastFieldId = null;
  _setUMBoxState('rgb',  false, null);
  _setUMBoxState('ndvi', false, null);
  _resetBoxProgress('rgb');
  _resetBoxProgress('ndvi');
  var selesaiBtn = document.getElementById('um-selesai');
  if (selesaiBtn) { selesaiBtn.disabled = true; selesaiBtn.textContent = 'Selesai'; }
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

document.getElementById('subplot-name-modal-overlay').addEventListener('click', function(e) {
  if (e.target.id === 'subplot-name-modal-overlay') cancelSubplotNamePrompt();
});
document.getElementById('subplot-name-input').addEventListener('keydown', function(e) {
  if (e.key === 'Enter') confirmSubplotNamePrompt();
});

// Drag-and-drop for RGB and NDVI boxes
['rgb', 'ndvi'].forEach(function(type) {
  var box = document.getElementById('um-' + type + '-box');
  if (!box) return;
  box.addEventListener('dragover', function(e) {
    e.preventDefault(); e.stopPropagation();
    box.classList.add('drag-over');
  });
  box.addEventListener('dragleave', function(e) {
    if (!box.contains(e.relatedTarget)) box.classList.remove('drag-over');
  });
  box.addEventListener('drop', function(e) {
    e.preventDefault(); e.stopPropagation();
    box.classList.remove('drag-over');
    var file = e.dataTransfer && e.dataTransfer.files[0];
    if (!file) return;
    if (type === 'rgb') _handleRGBFile(file);
    else                _handleNDVIFile(file);
  });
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

// Per-box progress (RGB and NDVI boxes each track their own real upload
// progress independently, visible simultaneously — see .um-box-progress).
function _setBoxProgress(type, pct) {
  var wrap  = document.getElementById('um-' + type + '-box-progress');
  var bar   = document.getElementById('um-' + type + '-box-bar');
  var pctEl = document.getElementById('um-' + type + '-box-pct');
  if (wrap) wrap.classList.add('visible');
  if (bar)  bar.style.width = pct + '%';
  if (pctEl) pctEl.textContent = pct + '%';
}

function _resetBoxProgress(type) {
  var wrap = document.getElementById('um-' + type + '-box-progress');
  var bar  = document.getElementById('um-' + type + '-box-bar');
  var pctEl = document.getElementById('um-' + type + '-box-pct');
  if (wrap) wrap.classList.remove('visible');
  if (bar)  bar.style.width = '0%';
  if (pctEl) pctEl.textContent = '0%';
}

// Shared handler for RGB file pick (input change or drag-drop) — order-independent
function _handleRGBFile(file) {
  if (!file) return;
  _umRGBFile    = file;
  _umUploadDone = false;
  _umLastImg    = null;
  _setUMBoxState('rgb', true, file.name);
  _setUMProgress(file.name, 0);
  if (_isRgbOrtho()) {
    // TIF orthomosaic — wait for user to click "Mulai Upload"
    var btn = document.getElementById('um-selesai');
    if (btn) { btn.disabled = false; btn.textContent = 'Mulai Upload'; }
  } else if (_isNdviOrtho()) {
    // RGB is a plain patch but NDVI box already holds an ortho TIF — still
    // require explicit "Mulai Upload" click rather than silently starting.
    var btn2 = document.getElementById('um-selesai');
    if (btn2) { btn2.disabled = false; btn2.textContent = 'Mulai Upload'; }
  } else {
    document.getElementById('um-selesai').disabled = true;
    _startUpload();   // regular drone JPG, no ortho involved: auto-upload
  }
}

// Shared handler for NDVI file pick (input change or drag-drop) — order-independent
function _handleNDVIFile(file) {
  if (!file) return;
  _umNDVIFile = file;
  _setUMBoxState('ndvi', true, file.name);
  // Case 1: RGB ortho already finished uploading — chain NDVI ortho upload now
  if (_isNdviOrtho() && _umUploadDone && _umRGBFile && _isRgbOrtho()) {
    var baseName = (document.getElementById('um-name').value || '').trim() || _umRGBFile.name;
    _uploadNdviOrtho(file, baseName, 1, _umLastFieldId);
    return;
  }
  // Case 2: NDVI dropped/selected as ortho TIF before RGB — still enable the
  // button so the user isn't stuck waiting on an upload that never starts.
  if (_isNdviOrtho() && !_umUploadDone) {
    var btn = document.getElementById('um-selesai');
    if (btn) { btn.disabled = false; btn.textContent = 'Mulai Upload'; }
  }
}

function onRGBSelected(input) {
  _handleRGBFile(input.files[0]);
}

function onNDVISelected(input) {
  _handleNDVIFile(input.files[0]);
}

// Returns true if the selected NDVI file is a TIF → treat as orthomosaic
function _isNdviOrtho() {
  if (!_umNDVIFile) return false;
  var ext = _umNDVIFile.name.split('.').pop().toLowerCase();
  return ext === 'tif' || ext === 'tiff';
}

// Returns true if the selected RGB file is a TIF → treat as RGB orthomosaic
function _isRgbOrtho() {
  if (!_umRGBFile) return false;
  var ext = _umRGBFile.name.split('.').pop().toLowerCase();
  return ext === 'tif' || ext === 'tiff';
}

// Called automatically when RGB file is selected — uses XHR for real progress
function _startUpload() {
  if (!_umRGBFile) return;
  // RGB is an orthomosaic TIF → single atomic plot upload (RGB + optional NDVI together)
  if (_isRgbOrtho()) { _startOrthoPlotUpload(); return; }

  var fieldName  = (document.getElementById('um-name').value || '').trim();
  var farmerName = (document.getElementById('um-farmer').value || '').trim();
  var token = getToken();
  if (!token) { showToast('Sesi habis, silakan login ulang'); return; }

  // NDVI is either bundled into THIS same request (plain image/patch NDVI)
  // or, if it's a TIF (recognized as an ortho), uploaded separately via its
  // own XHR right after RGB finishes — each case needs its own box-progress
  // handling so the NDVI box always reflects what's actually happening to it.
  var ndviIsBundled = !!(_umNDVIFile && !_isNdviOrtho());
  var ndviIsChained = !!(_umNDVIFile && _isNdviOrtho());

  var formData = new FormData();
  formData.append('file', _umRGBFile);
  if (ndviIsBundled) formData.append('ndvi_file', _umNDVIFile);
  if (fieldName)   formData.append('field_name', fieldName);
  if (farmerName)  formData.append('farmer_name', farmerName);

  _setUMProgress(_umRGBFile.name, 0);
  _setBoxProgress('rgb', 0);
  if (ndviIsBundled) _setBoxProgress('ndvi', 0);
  showUploadFloat(_umRGBFile.name);

  var xhr = new XMLHttpRequest();
  var _uploadStart = Date.now();

  xhr.open('POST', FIELDS_API_BASE + '/api/images/upload');
  xhr.setRequestHeader('Authorization', 'Bearer ' + token);

  xhr.upload.onprogress = function(e) {
    if (!e.lengthComputable) return;
    var pct    = Math.round(e.loaded / e.total * 100);
    var elapsed = (Date.now() - _uploadStart) / 1000;
    var rate   = elapsed > 0 ? e.loaded / elapsed : 0;
    var remSec = rate > 0 ? (e.total - e.loaded) / rate : null;
    _setUMProgress(_umRGBFile.name, pct);
    _setBoxProgress('rgb', pct);
    // Bundled in the same multipart body → its bytes move together with RGB's.
    if (ndviIsBundled) _setBoxProgress('ndvi', pct);
    updateUploadFloat(pct, _umRGBFile.name, remSec);
  };

  xhr.onload = function() {
    if (xhr.status >= 200 && xhr.status < 300) {
      var data = JSON.parse(xhr.responseText);
      _umLastImg     = apiImageToJS(data);
      _umLastFieldId = _umLastImg.fieldId || null;
      _umUploadDone  = true;
      _setUMProgress(_umRGBFile.name, 100);
      _setBoxProgress('rgb', 100);
      if (ndviIsBundled) _setBoxProgress('ndvi', 100);
      doneUploadFloat(_umRGBFile.name);
      overlayImageInstant(_umLastImg);
      document.getElementById('um-selesai').disabled = false;
      if (ndviIsChained) {
        _uploadNdviOrtho(_umNDVIFile, fieldName || _umNDVIFile.name, 1, _umLastFieldId);
      }
    } else {
      _setUMProgress(null, 0);
      _umUploadDone = false;
      hideUploadFloat();
      var msg = 'Upload gagal';
      try { msg = JSON.parse(xhr.responseText).detail || msg; } catch(e) {}
      showToast('Upload gagal: ' + msg);
    }
  };

  xhr.onerror = function() {
    _setUMProgress(null, 0);
    hideUploadFloat();
    showToast('Koneksi gagal saat mengunggah');
  };

  xhr.send(formData);
}

// Upload RGB (+ optional NDVI) orthomosaic as ONE atomic request. Backend
// creates the Field, auto-clips NDVI, and returns the fully computed Field —
// single request, single progress bar, no partial/orphaned state possible.
function _startOrthoPlotUpload() {
  var token      = getToken();
  var name       = (document.getElementById('um-name').value || '').trim() || _umRGBFile.name;
  var farmerName = (document.getElementById('um-farmer').value || '').trim();
  if (!token) { showToast('Sesi habis, silakan login ulang'); return; }

  var hasNdvi = !!(_umNDVIFile && _isNdviOrtho());

  var fd = new FormData();
  fd.append('name', name);
  if (farmerName) fd.append('farmer', farmerName);
  fd.append('rgb_file', _umRGBFile);
  if (hasNdvi) fd.append('ndvi_file', _umNDVIFile);

  _setUMProgress(_umRGBFile.name, 0);
  _setBoxProgress('rgb', 0);
  if (hasNdvi) _setBoxProgress('ndvi', 0);
  showUploadFloat(hasNdvi ? (_umRGBFile.name + ' + ' + _umNDVIFile.name) : _umRGBFile.name, 1);

  var xhr   = new XMLHttpRequest();
  var start = Date.now();

  xhr.open('POST', FIELDS_API_BASE + '/api/orthomosaic/upload-plot');
  xhr.setRequestHeader('Authorization', 'Bearer ' + token);

  xhr.upload.onprogress = function(e) {
    if (!e.lengthComputable) return;
    var pct     = Math.round(e.loaded / e.total * 100);
    var elapsed = (Date.now() - start) / 1000;
    var rate    = elapsed > 0 ? e.loaded / elapsed : 0;
    var remSec  = rate > 0 ? (e.total - e.loaded) / rate : null;
    _setUMProgress(_umRGBFile.name, pct);
    // Sent as one combined multipart body, so both files' bytes move
    // together — both boxes reflect the same real combined progress.
    _setBoxProgress('rgb', pct);
    if (hasNdvi) _setBoxProgress('ndvi', pct);
    updateUploadFloat(pct, _umRGBFile.name, remSec);
  };

  xhr.onload = function() {
    if (xhr.status === 201) {
      _umUploadDone = true;
      _setUMProgress(_umRGBFile.name, 100);
      _setBoxProgress('rgb', 100);
      if (hasNdvi) _setBoxProgress('ndvi', 100);
      doneUploadFloat(_umRGBFile.name);

      var selesaiBtn = document.getElementById('um-selesai');
      if (selesaiBtn) { selesaiBtn.disabled = false; selesaiBtn.textContent = 'Selesai'; }

      var newField = JSON.parse(xhr.responseText);
      _umLastFieldId = newField.id;

      // Sequenced, not parallel: activateField() below looks up this field's
      // ortho from the _orthoMosaics cache, so that cache must already
      // contain the just-uploaded mosaic before activateField runs.
      loadOrthoMosaics().then(function() {
        return loadFieldsFromAPI();
      }).then(function(fields) {
        FIELDS = fields;
        renderAllFields();
        // Pan/zoom to the new plot and open its detail panel with full stats
        var poly = polygons[newField.id];
        if (poly) map.flyToBounds(poly.getBounds(), { padding: [40, 40], duration: 0.8 });
        activateField(newField.id);
      });
    } else {
      _setUMProgress(null, 0);
      _umUploadDone = false;
      hideUploadFloat();
      var retryBtn = document.getElementById('um-selesai');
      if (retryBtn) { retryBtn.disabled = false; retryBtn.textContent = 'Mulai Upload'; }
      var msg = 'Upload petak gagal';
      try { msg = JSON.parse(xhr.responseText).detail || msg; } catch(e) {}
      showToast(msg);
    }
  };

  xhr.onerror = function() {
    _setUMProgress(null, 0);
    hideUploadFloat();
    var selesaiBtn = document.getElementById('um-selesai');
    if (selesaiBtn) { selesaiBtn.disabled = false; selesaiBtn.textContent = 'Mulai Upload'; }
    showToast('Koneksi gagal saat mengunggah');
  };

  xhr.send(fd);
}

// Upload an NDVI TIF as an orthomosaic — updates the existing floating panel in-place
function _uploadNdviOrtho(file, name, totalItems, fieldId) {
  var token = getToken();
  if (!token) return;

  var fd = new FormData();
  fd.append('name', name + ' (NDVI)');
  fd.append('mosaic_type', 'ndvi');
  fd.append('file', file);
  if (fieldId != null) fd.append('field_id', fieldId);

  // Update panel in-place: keep/reset title, switch filename + reset bar
  if (_ufpHideTimer) { clearTimeout(_ufpHideTimer); _ufpHideTimer = null; }
  var _titleEl = document.getElementById('ufp-title');
  if (_titleEl && _titleEl.textContent === 'Upload selesai') {
    _titleEl.textContent = 'Mengupload ' + (totalItems || 1) + ' item';
  }
  var _fnEl    = document.getElementById('ufp-filename');
  var _stEl    = document.getElementById('ufp-status');
  var _pctEl   = document.getElementById('ufp-pct');
  var _fillEl  = document.getElementById('ufp-bar-fill');
  var _spinner = document.getElementById('ufp-spinner');
  var _check   = document.getElementById('ufp-check');
  if (_fnEl)    _fnEl.textContent    = file.name;
  if (_stEl)    _stEl.textContent    = 'Menyiapkan upload…';
  if (_pctEl)   _pctEl.textContent   = '0%';
  if (_fillEl)  _fillEl.style.width  = '0%';
  if (_spinner) _spinner.style.display = '';
  if (_check)   _check.style.display  = 'none';
  var _panel = document.getElementById('upload-float-panel');
  if (_panel) _panel.style.display = 'block';
  _setBoxProgress('ndvi', 0);

  var xhr2  = new XMLHttpRequest();
  var start = Date.now();

  xhr2.open('POST', FIELDS_API_BASE + '/api/orthomosaic/upload');
  xhr2.setRequestHeader('Authorization', 'Bearer ' + token);

  xhr2.upload.onprogress = function(e) {
    if (!e.lengthComputable) return;
    var pct    = Math.round(e.loaded / e.total * 100);
    var elapsed = (Date.now() - start) / 1000;
    var rate   = elapsed > 0 ? e.loaded / elapsed : 0;
    var remSec = rate > 0 ? (e.total - e.loaded) / rate : null;
    _setBoxProgress('ndvi', pct);
    updateUploadFloat(pct, file.name, remSec);
  };

  xhr2.onload = function() {
    if (xhr2.status === 201) {
      _setBoxProgress('ndvi', 100);
      doneUploadFloat(file.name);
      if (fieldId != null) {
        try {
          var resp = JSON.parse(xhr2.responseText);
          if (resp.field_stats_error) {
            console.warn('[ortho] field stats not computed:', resp.field_stats_error);
          }
        } catch(e) {}
        // Sequenced: activateField() needs the fresh mosaic already cached.
        loadOrthoMosaics().then(function() {
          return loadFieldsFromAPI();
        }).then(function(fields) {
          FIELDS = fields;
          renderAllFields();
          activateField(fieldId);
        });
      } else {
        loadOrthoMosaics();
      }
    } else {
      hideUploadFloat();
      var msg = 'Ortomosaik gagal disimpan';
      try { msg = JSON.parse(xhr2.responseText).detail || msg; } catch(e) {}
      showToast(msg);
    }
  };

  xhr2.onerror = function() {
    hideUploadFloat();
    showToast('Koneksi gagal untuk ortomosaik');
  };

  xhr2.send(fd);
}

// ---- Floating upload panel ----
function showUploadFloat(filename, totalItems) {
  if (_ufpHideTimer) { clearTimeout(_ufpHideTimer); _ufpHideTimer = null; }
  var panel = document.getElementById('upload-float-panel');
  if (!panel) return;
  var n = (totalItems && totalItems > 1) ? totalItems : 1;
  document.getElementById('ufp-title').textContent    = 'Mengupload ' + n + ' item';
  document.getElementById('ufp-filename').textContent  = filename;
  document.getElementById('ufp-status').textContent    = 'Menyiapkan upload…';
  document.getElementById('ufp-pct').textContent       = '0%';
  document.getElementById('ufp-bar-fill').style.width  = '0%';
  document.getElementById('ufp-spinner').style.display = '';
  document.getElementById('ufp-check').style.display   = 'none';
  panel.style.display = 'block';
  if (_ufpMinimized) document.getElementById('ufp-body').style.display = 'none';
}

function updateUploadFloat(pct, filename, remainingSec) {
  var fnEl   = document.getElementById('ufp-filename');
  var stEl   = document.getElementById('ufp-status');
  var pctEl  = document.getElementById('ufp-pct');
  var fillEl = document.getElementById('ufp-bar-fill');
  if (fnEl)   fnEl.textContent  = filename;
  if (pctEl)  pctEl.textContent = pct + '%';
  if (fillEl) fillEl.style.width = pct + '%';
  if (stEl) {
    if (remainingSec === null || remainingSec <= 0) {
      stEl.textContent = 'Mengunggah…';
    } else if (remainingSec < 60) {
      stEl.textContent = 'Sebentar lagi…';
    } else if (remainingSec < 3600) {
      stEl.textContent = Math.ceil(remainingSec / 60) + ' menit lagi…';
    } else {
      stEl.textContent = Math.ceil(remainingSec / 3600) + ' jam lagi…';
    }
  }
}

function doneUploadFloat(filename) {
  var titleEl  = document.getElementById('ufp-title');
  var fnEl     = document.getElementById('ufp-filename');
  var stEl     = document.getElementById('ufp-status');
  var pctEl    = document.getElementById('ufp-pct');
  var fillEl   = document.getElementById('ufp-bar-fill');
  var spinner  = document.getElementById('ufp-spinner');
  var check    = document.getElementById('ufp-check');
  if (titleEl) titleEl.textContent  = 'Upload selesai';
  if (fnEl)    fnEl.textContent     = filename;
  if (stEl)    stEl.textContent     = '';
  if (pctEl)   pctEl.textContent    = '100%';
  if (fillEl)  fillEl.style.width   = '100%';
  if (spinner) spinner.style.display = 'none';
  if (check)   check.style.display   = '';
  _ufpHideTimer = setTimeout(hideUploadFloat, 5000);
}

function hideUploadFloat() {
  if (_ufpHideTimer) { clearTimeout(_ufpHideTimer); _ufpHideTimer = null; }
  var panel = document.getElementById('upload-float-panel');
  if (panel) panel.style.display = 'none';
}

function toggleUfpMinimize() {
  _ufpMinimized = !_ufpMinimized;
  var body = document.getElementById('ufp-body');
  var btn  = document.getElementById('ufp-minimize-btn');
  if (body) body.style.display = _ufpMinimized ? 'none' : 'block';
  if (btn)  btn.textContent    = _ufpMinimized ? '▲' : '▼';
}

// Called when user clicks "Mulai Upload" (TIF ortho) or "Selesai" (after upload)
function submitUploadModal() {
  // NDVI ortho selected but no RGB file at all — can't start, tell user why
  if (!_umRGBFile && _umNDVIFile && _isNdviOrtho() && !_umUploadDone) {
    showToast('Upload juga citra RGB sebelum memulai');
    return;
  }
  // Either side is an ortho TIF and not yet uploaded → start the upload now
  if (_umRGBFile && !_umUploadDone && (_isRgbOrtho() || _isNdviOrtho())) {
    var btn = document.getElementById('um-selesai');
    if (btn) { btn.disabled = true; btn.textContent = 'Mengupload…'; }
    _startUpload();
    return;
  }
  if (!_umUploadDone) return;

  var img = _umLastImg;   // null when only orthomosaics were uploaded (no drone JPG)
  closeUploadModal();
  showToast('Upload berhasil');

  if (img) {
    // Normal drone image flow — refresh fields, images, activate field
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
        if (img.fieldId) activateField(img.fieldId);
      })
      .catch(function(err) {
        console.error('[upload] Refresh failed:', err);
      });
  } else {
    // Ortho-only mode — just refresh ortho mosaics list
    loadOrthoMosaics();
  }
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

// ====================================================
// ORTHOMOSAIC — Auto-overlay + Clip section
// ====================================================

var _orthoMosaics = [];   // ALL mosaics cached from server
var _orthoSlots    = {};  // key "fieldId:type" -> { mosaicId, previewUrl, fieldId, type, overlay, blobUrl }
                          // One persistent overlay PER FIELD PER TYPE, created
                          // once and kept on the map forever — visibility is
                          // controlled purely via opacity (layer + eye-hide
                          // state), so unhiding a petak is instant, no fetch
                          // delay, and multiple fields' images can be shown
                          // at once if the user unhides more than one.

// Fetch auth-gated image → Blob URL (async, calls cb(url))
function _authBlobUrl(path, cb) {
  var token = getToken();
  fetch(FIELDS_API_BASE + path, { headers: { 'Authorization': 'Bearer ' + token } })
    .then(function(r) { if (!r.ok) throw new Error(r.status); return r.blob(); })
    .then(function(blob) { cb(URL.createObjectURL(blob)); })
    .catch(function(err) { console.error('[ortho] blob fetch failed:', err); });
}

// Load ALL mosaics, then ensure every field's RGB/NDVI overlay slot exists.
// Returns the promise so callers that need the cache fresh (e.g. right after
// uploading a new mosaic) can chain off it instead of racing two fetches.
function loadOrthoMosaics() {
  var token = getToken();
  if (!token) return Promise.resolve();
  return fetch(FIELDS_API_BASE + '/api/orthomosaic/', {
    headers: { 'Authorization': 'Bearer ' + token }
  })
  .then(function(r) { return r.json(); })
  .then(function(data) {
    _orthoMosaics = Array.isArray(data) ? data : [];
    _syncAllOrthoSlots();
  })
  .catch(function(err) { console.error('[ortho] load failed:', err); });
}

// Create (once) or refresh a persistent overlay slot for every current
// mosaic, and tear down slots whose mosaic no longer exists (deleted/
// replaced). Each slot is added to the map immediately at opacity 0/visible
// per current state — the image is always "loaded", visibility is a pure
// opacity toggle, never a re-fetch.
function _syncAllOrthoSlots() {
  var seenKeys = {};

  _orthoMosaics.forEach(function(mosaic) {
    if (mosaic.field_id == null) return; // legacy/orphan mosaic — no field to key by
    var key = mosaic.field_id + ':' + mosaic.mosaic_type;
    seenKeys[key] = true;
    var slot = _orthoSlots[key];

    // Same mosaic already loaded (compared by preview_url — a UUID-based
    // filename, globally unique per upload — not the numeric DB id, since
    // SQLite reuses low integer ids once a table is fully emptied).
    if (slot && slot.previewUrl === mosaic.preview_url) {
      _syncSlotOpacity(slot);
      return;
    }
    if (slot) {
      try { map.removeLayer(slot.overlay); } catch(e) {}
      try { URL.revokeObjectURL(slot.blobUrl); } catch(e) {}
      delete _orthoSlots[key];
    }
    if (!mosaic.bounds || !mosaic.preview_url) return;

    var b    = mosaic.bounds;
    var bnds = [[b.south, b.west], [b.north, b.east]];
    _authBlobUrl(mosaic.preview_url, function(blobUrl) {
      var newSlot = {
        mosaicId: mosaic.id, previewUrl: mosaic.preview_url,
        fieldId: mosaic.field_id, type: mosaic.mosaic_type, blobUrl: blobUrl
      };
      newSlot.overlay = L.imageOverlay(blobUrl, bnds, { opacity: 0, zIndex: 350 }).addTo(map);
      _orthoSlots[key] = newSlot;
      _syncSlotOpacity(newSlot);
      _repaintPolygons();
    });
  });

  // Tear down slots whose mosaic was deleted server-side
  Object.keys(_orthoSlots).forEach(function(key) {
    if (seenKeys[key]) return;
    var slot = _orthoSlots[key];
    try { map.removeLayer(slot.overlay); } catch(e) {}
    try { URL.revokeObjectURL(slot.blobUrl); } catch(e) {}
    delete _orthoSlots[key];
    _repaintPolygons();
  });
}

function _syncSlotOpacity(slot) {
  var hidden  = !!_hiddenFieldIds[slot.fieldId];
  var visible = (slot.type === currentLayer) && !hidden;
  slot.overlay.setOpacity(visible ? 0.80 : 0);
}

// Re-sync every slot's opacity — call after setLayer() (layer changed) or
// after toggling a field's eye-hide state.
function _syncOrthoOpacity() {
  Object.keys(_orthoSlots).forEach(function(key) {
    _syncSlotOpacity(_orthoSlots[key]);
  });
}

// Does THIS specific field currently have a visible ortho overlay for the
// current layer? Drives that field's own polygon outline-vs-fill styling —
// scoped per-field now, not a map-wide flag, so one field's image showing
// doesn't force every OTHER field's polygon into outline-only too.
function _fieldOrthoIsActive(fieldId) {
  var slot = _orthoSlots[fieldId + ':' + currentLayer];
  return !!slot && !_hiddenFieldIds[fieldId];
}

// True if ANY field currently has a visible ortho overlay for the current
// layer — used only to decide whether to suppress map-wide popups.
function _orthoIsActive() {
  return Object.keys(_orthoSlots).some(function(key) {
    var slot = _orthoSlots[key];
    return slot.type === currentLayer && !_hiddenFieldIds[slot.fieldId];
  });
}

// Repaint all field polygons with current style (call after ortho slots change)
function _repaintPolygons() {
  FIELDS.forEach(function(f) {
    var poly = polygons[f.id];
    if (poly) poly.setStyle(getStyle(f, f.id === activeId));
  });
  if (_orthoIsActive()) map.closePopup();
}

function _escHtml(s) {
  return String(s)
    .replace(/&/g,'&amp;').replace(/</g,'&lt;')
    .replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
