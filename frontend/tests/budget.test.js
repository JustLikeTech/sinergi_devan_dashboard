import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';

const PAGES = path.resolve('public/js/pages');
const IMPORT = /(?:import|export)\s+(?:[^'"]*?\sfrom\s+)?['"](\.[^'"]+)['"]/g;

function collect(file, seen = new Set()) {
  if (seen.has(file)) return seen;
  seen.add(file);
  const src = fs.readFileSync(file, 'utf8');
  for (const m of src.matchAll(IMPORT)) collect(path.resolve(path.dirname(file), m[1]), seen);
  return seen;
}

for (const name of fs.readdirSync(PAGES).filter((f) => f.endsWith('.js'))) {
  test(`${name} with its imports is under 200 KB gzipped`, () => {
    const files = collect(path.join(PAGES, name));
    const size = zlib.gzipSync(Buffer.concat([...files].map((f) => fs.readFileSync(f)))).length;
    console.log(`${name}: ${files.size} modules, ${size} B gzipped`);
    assert.ok(size < 204800);
  });
}
