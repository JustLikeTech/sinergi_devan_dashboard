import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  ringProblem, pathLengthM, approxAreaHa, parseCoordText, acceptGpsPoint, toLngLat, formatDistance,
} from '../public/js/lib/geo.js';

const SQUARE = [[-8.3, 113.6], [-8.3, 113.601], [-8.301, 113.601], [-8.301, 113.6]];
const BOWTIE = [[-8.3, 113.6], [-8.301, 113.601], [-8.3, 113.601], [-8.301, 113.6]];

test('ringProblem accepts a square and sizes it', () => {
  assert.equal(ringProblem(SQUARE), null);
  const ha = approxAreaHa(SQUARE);
  assert.ok(ha > 1.2 && ha < 1.25, String(ha));
});

test('ringProblem messages, in check order', () => {
  assert.equal(ringProblem(BOWTIE), 'Garis batas tidak boleh saling memotong. Ubah titik yang bersilangan.');
  assert.equal(ringProblem(SQUARE.slice(0, 2)), 'Batas lahan butuh minimal 3 titik.');
  assert.equal(ringProblem([[-8.3, 113.6], [-8.3, 113.601], [113.6, -8.3]]),
    'Titik di luar wilayah Indonesia. Periksa urutan lintang dan bujur.');
  const many = Array.from({ length: 501 }, (_, i) => [-8.3 - i * 1e-6, 113.6 + (i % 2) * 1e-6]);
  assert.equal(ringProblem(many), 'Batas lahan paling banyak 500 titik.');
});

test('pathLengthM is haversine', () => {
  assert.ok(Math.abs(pathLengthM([[-8.3, 113.6], [-8.3, 113.601]]) - 110.0) < 0.5);
  assert.equal(pathLengthM([[-8.3, 113.6]]), 0);
});

test('formatDistance switches to km from 1000 m', () => {
  assert.equal(formatDistance(110.04), '110,0 m');
  assert.equal(formatDistance(1000), '1,00 km');
});

test('parseCoordText reads lines with comma, space or semicolon', () => {
  const r = parseCoordText('-8.3001, 113.6002\n-8.3001 113.6012\n\n-8.3011;113.6012');
  assert.equal(r.points.length, 3);
  assert.deepEqual(r.points[2], [-8.3011, 113.6012]);
  assert.equal(parseCoordText('-8.3, abc').error, 'Baris 1 tidak dapat dibaca. Tulis: lintang, bujur (contoh: -8.3001, 113.6002).');
});

test('acceptGpsPoint filters by accuracy and movement', () => {
  assert.equal(acceptGpsPoint(null, { lat: -8.3, lng: 113.6, accuracy: 8 }), true);
  assert.equal(acceptGpsPoint(null, { lat: -8.3, lng: 113.6, accuracy: 25 }), false);
  const prev = [-8.3, 113.6];
  const north = (m) => ({ lat: -8.3 + m / 111195, lng: 113.6, accuracy: 5 });
  assert.equal(acceptGpsPoint(prev, north(2)), false);
  assert.equal(acceptGpsPoint(prev, north(4)), true);
});

test('toLngLat swaps order', () => assert.deepEqual(toLngLat([[-8.3, 113.6]]), [[113.6, -8.3]]));
