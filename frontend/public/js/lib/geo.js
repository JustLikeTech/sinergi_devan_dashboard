// Pure geometry for the drawing tools. Points are [lat, lng].
import { formatDecimal } from './format.js';

export const ID_BOUNDS = { latMin: -12, latMax: 7, lngMin: 90, lngMax: 145 };
const R = 6371008.8;
const rad = (d) => (d * Math.PI) / 180;

export function pathLengthM(points) {
  let sum = 0;
  for (let i = 1; i < points.length; i += 1) {
    const [a, b] = [points[i - 1], points[i]];
    const dLat = rad(b[0] - a[0]);
    const dLng = rad(b[1] - a[1]);
    const s = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a[0])) * Math.cos(rad(b[0])) * Math.sin(dLng / 2) ** 2;
    sum += 2 * R * Math.asin(Math.sqrt(s));
  }
  return sum;
}

export const formatDistance = (m) => (m >= 1000 ? `${formatDecimal(m / 1000, 2)} km` : `${formatDecimal(m, 1)} m`);

// Shoelace on a local equirectangular projection; display only ("±"), the server computes the real area.
export function approxAreaHa(points) {
  if (points.length < 3) return 0;
  const lat0 = points.reduce((s, p) => s + p[0], 0) / points.length;
  const xy = points.map(([lat, lng]) => [rad(lng) * R * Math.cos(rad(lat0)), rad(lat) * R]);
  let sum = 0;
  xy.forEach(([x, y], i) => {
    const [x2, y2] = xy[(i + 1) % xy.length];
    sum += x * y2 - x2 * y;
  });
  return Math.abs(sum) / 2 / 10000;
}

const orient = (a, b, c) => Math.sign((b[1] - a[1]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[1] - a[1]));
const within = (a, b, c) => Math.min(a[0], b[0]) <= c[0] && c[0] <= Math.max(a[0], b[0])
  && Math.min(a[1], b[1]) <= c[1] && c[1] <= Math.max(a[1], b[1]);

function segmentsCross(p1, p2, p3, p4) {
  const [o1, o2, o3, o4] = [orient(p1, p2, p3), orient(p1, p2, p4), orient(p3, p4, p1), orient(p3, p4, p2)];
  if (o1 !== o2 && o3 !== o4) return true;
  return (o1 === 0 && within(p1, p2, p3)) || (o2 === 0 && within(p1, p2, p4))
    || (o3 === 0 && within(p3, p4, p1)) || (o4 === 0 && within(p3, p4, p2));
}

export function ringProblem(points) {
  const n = points.length;
  if (n < 3) return 'Batas lahan butuh minimal 3 titik.';
  if (n > 500) return 'Batas lahan paling banyak 500 titik.';
  const { latMin, latMax, lngMin, lngMax } = ID_BOUNDS;
  if (points.some(([lat, lng]) => !(lat >= latMin && lat <= latMax && lng >= lngMin && lng <= lngMax))) {
    return 'Titik di luar wilayah Indonesia. Periksa urutan lintang dan bujur.';
  }
  // shortcut: O(n²) edge test, fine up to the 500-point cap
  for (let i = 0; i < n; i += 1) {
    for (let j = i + 2; j < n; j += 1) {
      if (i === 0 && j === n - 1) continue; // first and last edge share a vertex
      if (segmentsCross(points[i], points[(i + 1) % n], points[j], points[(j + 1) % n])) {
        return 'Garis batas tidak boleh saling memotong. Ubah titik yang bersilangan.';
      }
    }
  }
  return null;
}

export function parseCoordText(text) {
  const points = [];
  const lines = text.split(/\r?\n/);
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i].trim();
    if (!line) continue;
    const parts = line.split(/[,;\s]+/);
    const nums = parts.map(Number);
    if (parts.length !== 2 || !nums.every(Number.isFinite)) {
      return { error: `Baris ${i + 1} tidak dapat dibaca. Tulis: lintang, bujur (contoh: -8.3001, 113.6002).` };
    }
    points.push(nums);
  }
  return { points };
}

export function acceptGpsPoint(prev, pos, { minMoveM = 3, maxAccuracyM = 15 } = {}) {
  if (!(pos.accuracy <= maxAccuracyM)) return false;
  return !prev || pathLengthM([prev, [pos.lat, pos.lng]]) >= minMoveM;
}

export const toLngLat = (points) => points.map(([lat, lng]) => [lng, lat]);
