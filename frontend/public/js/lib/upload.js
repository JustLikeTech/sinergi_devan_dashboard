import { ApiError, OFFLINE_MSG, SERVER_MSG, responseError } from './api.js';

// XMLHttpRequest because fetch reports no upload progress (R65).
export function uploadFile(url, form, { onProgress } = {}) {
  const xhr = new XMLHttpRequest();
  const promise = new Promise((resolve, reject) => {
    xhr.open('POST', url);
    xhr.withCredentials = true;
    xhr.responseType = 'text';
    if (onProgress) {
      xhr.upload.onprogress = (e) => { if (e.lengthComputable && e.total) onProgress(e.loaded / e.total); };
    }
    xhr.onerror = xhr.ontimeout = () => reject(new ApiError(0, 'offline', OFFLINE_MSG));
    xhr.onabort = () => reject(new ApiError(0, 'aborted', 'Unggahan dibatalkan.'));
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.response); } catch { data = null; }
      if (xhr.status >= 200 && xhr.status < 300) {
        if (data === null) reject(new ApiError(xhr.status, 'server_error', SERVER_MSG));
        else resolve(data);
      } else {
        reject(responseError(xhr.status, data, xhr.getResponseHeader('Retry-After')));
      }
    };
    xhr.send(form);
  });
  return { promise, abort: () => xhr.abort() };
}
