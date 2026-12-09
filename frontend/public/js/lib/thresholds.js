// NDVI class lower bounds: pure maths shared by Unggah (settings) and Hasil Analisis (threshold bar), R88.
const DOMAIN_LO = -0.2; // the bar draws -0.2..1 so Non Vegetasi stays visible (R68)
const DOMAIN_HI = 1;
const DESC_MSG = 'Batas bawah kelas harus menurun dari kelas tertinggi ke terendah.';

// thresholds is {code: lo} ordered high -> low; the lowest class is pinned at -1 and not editable.
export const editableBounds = (thresholds) => Object.entries(thresholds).slice(0, -1).map(([code, lo]) => ({ code, lo }));

// Same messages as classify.validate_lower_bounds; the last editable bound must stay above the pinned -1.
export function checkBounds(entries) {
  for (const { code, lo } of entries) {
    if (!Number.isFinite(lo) || lo < -1 || lo > 1) return `Batas kelas '${code}' harus berada di antara -1 dan 1.`;
  }
  const los = entries.map((e) => e.lo);
  if (los.some((v, i) => i > 0 && v >= los[i - 1]) || los.at(-1) <= -1) return DESC_MSG;
  return null;
}

export function barSegments(thresholds, classRows) {
  const clamp = (x) => Math.min(DOMAIN_HI, Math.max(DOMAIN_LO, x));
  let upper = DOMAIN_HI;
  return classRows.map((r) => {
    const from = clamp(thresholds[r.code] ?? r.ndvi_min);
    const to = upper;
    upper = from;
    return { code: r.code, label: r.label_id ?? r.label, color: r.color_hex ?? r.color, from, to,
      widthPct: Math.round(((to - from) / (DOMAIN_HI - DOMAIN_LO)) * 10000) / 100 };
  });
}

export const thresholdInputs = (classes) => classes.slice(0, -1).map((c) => ({
  name: `th_${c.code}`, label: c.label_id, value: String(c.ndvi_min), step: '0.01', min: '-1', max: '1',
}));
