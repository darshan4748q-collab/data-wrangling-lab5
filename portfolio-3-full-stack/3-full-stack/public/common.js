// Shared helpers. All data is inserted as text, never as HTML.
async function api(path, method = "GET", body, token) {
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(path, { method, headers, body: body && JSON.stringify(body) });
  const text = await res.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; }
  catch { throw new Error(res.ok ? "Unexpected response from server." : `Request failed (${res.status}).`); }
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status}).`);
  return data;
}
function el(tag, text, props = {}) {
  const node = Object.assign(document.createElement(tag), props);
  if (text) node.textContent = text;
  return node;
}
const $ = (s) => document.querySelector(s);
