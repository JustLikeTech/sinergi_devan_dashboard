export const OFFLINE_MSG = 'Tidak ada koneksi internet. Periksa data seluler atau Wi-Fi, lalu coba lagi.';
export const SERVER_MSG = 'Terjadi kesalahan pada server. Coba lagi beberapa saat lagi.';

const SESSION_CODES = ['unauthorized', 'session_expired', 'account_suspended'];

export class ApiError extends Error {
  constructor(status, code, detail, { errors = null, body = null, retryAfter = null } = {}) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.errors = errors;
    this.body = body;
    this.retryAfter = retryAfter;
  }
}

let unauthorizedHandler = null;
export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = fn;
}

export async function api(path, { method = 'GET', json, form, token } = {}) {
  const headers = {};
  let body;
  if (json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(json);
  } else if (form) {
    body = form;
  }
  if (token) headers.Authorization = `Bearer ${token}`;

  let res;
  try {
    res = await fetch(path, { method, headers, body, credentials: 'same-origin' });
  } catch {
    throw new ApiError(0, 'offline', OFFLINE_MSG);
  }
  if (res.status === 204) return null;

  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (res.ok) {
    if (data === null) throw new ApiError(res.status, 'server_error', SERVER_MSG);
    return data;
  }

  const ra = parseInt(res.headers.get('Retry-After'), 10);
  const err = data && typeof data === 'object' && typeof data.detail === 'string'
    ? new ApiError(res.status, data.code || 'server_error', data.detail, {
        errors: data.errors || null, body: data, retryAfter: Number.isNaN(ra) ? null : ra,
      })
    : new ApiError(res.status, 'server_error', SERVER_MSG, { body: data });
  if (res.status === 401 && !token && SESSION_CODES.includes(err.code) && unauthorizedHandler) unauthorizedHandler(err);
  throw err;
}
