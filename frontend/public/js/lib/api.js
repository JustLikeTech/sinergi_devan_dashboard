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

// Error mapping shared by api(), uploadFile and downloadFile; session codes go to the unauthorized handler.
export function responseError(status, data, retryAfterHeader, { token } = {}) {
  const ra = parseInt(retryAfterHeader, 10);
  const err = data && typeof data === 'object' && typeof data.detail === 'string'
    ? new ApiError(status, data.code || 'server_error', data.detail, {
        errors: data.errors || null, body: data, retryAfter: Number.isNaN(ra) ? null : ra,
      })
    : new ApiError(status, 'server_error', SERVER_MSG, { body: data });
  if (status === 401 && !token && SESSION_CODES.includes(err.code) && unauthorizedHandler) unauthorizedHandler(err);
  return err;
}

async function request(path, { method = 'GET', json, form, token } = {}) {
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
  if (res.status === 204) return { res, data: null };

  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (res.ok) {
    if (data === null) throw new ApiError(res.status, 'server_error', SERVER_MSG);
    return { res, data };
  }
  throw responseError(res.status, data, res.headers.get('Retry-After'), { token });
}

export async function api(path, opts) {
  return (await request(path, opts)).data;
}

export async function apiPage(path) {
  const { res, data } = await request(path);
  const total = parseInt(res.headers.get('X-Total-Count'), 10);
  const items = Array.isArray(data) ? data : [];
  return { items, total: Number.isNaN(total) ? items.length : total };
}
