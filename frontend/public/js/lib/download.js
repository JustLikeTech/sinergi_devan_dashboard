import { ApiError, OFFLINE_MSG, responseError } from './api.js';
import { h } from './ui.js';

const fileName = (res, url) => /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '')?.[1]
  || decodeURIComponent(new URL(url, location.href).pathname.split('/').filter(Boolean).pop() || 'unduhan');

// fetch + blob so an expired session redirects to login (via responseError) instead of saving a JSON error.
export async function downloadFile(url) {
  let res;
  try {
    res = await fetch(url, { credentials: 'same-origin' });
  } catch {
    throw new ApiError(0, 'offline', OFFLINE_MSG);
  }
  if (!res.ok) {
    let data = null;
    try { data = await res.json(); } catch { data = null; }
    throw responseError(res.status, data, res.headers.get('Retry-After'));
  }
  const blob = await res.blob();
  const a = h('a', { href: URL.createObjectURL(blob), download: fileName(res, url) });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 0); // Safari may start the download after click() returns
}
