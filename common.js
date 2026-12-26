// bits both pages need.
// Normally the page and the API come from the same server, so API stays ''.
// If the page was opened from some other local server (an editor's live preview, say),
// the first call fails and we fall back to the real server on port 8000.
let API = sessionStorage.getItem('apiBase') || '';
const FALLBACK = 'http://127.0.0.1:8000';
const isLocal = ['127.0.0.1', 'localhost'].includes(location.hostname);

const $ = sel => document.querySelector(sel);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

async function send(base, path, opts) {
  const res = await fetch(base + path, opts);
  return [res, await res.json()];
}

async function call(path, body, deskKey) {
  const opts = { headers: {} };
  if (deskKey !== undefined) opts.headers['X-Desk-Key'] = deskKey;
  if (body !== undefined) { opts.method = 'POST'; opts.body = JSON.stringify(body); }

  let res, data;
  try {
    [res, data] = await send(API, path, opts);
  } catch {
    if (API === '' && isLocal && location.port !== '8000') {
      try {
        [res, data] = await send(FALLBACK, path, opts);
        API = FALLBACK;
        sessionStorage.setItem('apiBase', API);
      } catch { throw new Error("Can't reach the server. Is server.py running?"); }
    } else {
      throw new Error("Can't reach the server. Is server.py running?");
    }
  }
  if (!res.ok) { const e = new Error(data.error); e.status = res.status; throw e; }
  return data;
}

function when(iso, tz, opts) {
  return new Date(iso).toLocaleString([], { timeZone: tz, ...opts });
}