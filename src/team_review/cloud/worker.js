// Team Review, read-only snapshot on Cloudflare Workers. Generated into ~/.team-review/publish/ by `team-review publish`.
//
// Cloudflare Access sits in front and signs people in with an email code. This Worker checks the Access JWT itself
// (signature, audience, expiry), so a request that skips Access is still refused, then maps the email to a viewer:
//   VIEWERS = {"boss@x.com": "manager", "dev@x.com": "3", ...}
// The manager reads _data/m/..., engineer 3 reads only _data/e/3/... and _data/day/3/... . Anything else is a 404.

const JSON_HEADERS = { "content-type": "application/json; charset=utf-8", "cache-control": "private, no-store" };
const SECURITY = {
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "x-frame-options": "DENY",
};
let jwks = null, jwksAt = 0;

const b64url = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));
const text = (s, status) => new Response(s, { status, headers: { "content-type": "text/plain; charset=utf-8", ...SECURITY } });

async function keys(team) {
  if (!jwks || Date.now() - jwksAt > 3600e3) {
    const r = await fetch(`https://${team}.cloudflareaccess.com/cdn-cgi/access/certs`);
    if (!r.ok) throw new Error("certs");
    jwks = (await r.json()).keys; jwksAt = Date.now();
  }
  return jwks;
}

// Returns the verified email, or null.
async function accessEmail(req, env) {
  const token = req.headers.get("cf-access-jwt-assertion");
  if (!token || !env.ACCESS_TEAM || !env.ACCESS_AUD) return null;
  const [h, p, s] = token.split(".");
  if (!h || !p || !s) return null;
  let header, payload;
  try { header = JSON.parse(new TextDecoder().decode(b64url(h))); payload = JSON.parse(new TextDecoder().decode(b64url(p))); } catch { return null; }
  if (header.alg !== "RS256") return null;
  const jwk = (await keys(env.ACCESS_TEAM)).find((k) => k.kid === header.kid);
  if (!jwk) return null;
  const key = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
  const ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64url(s), new TextEncoder().encode(`${h}.${p}`));
  if (!ok) return null;
  const now = Date.now() / 1000;
  const aud = Array.isArray(payload.aud) ? payload.aud : [payload.aud];
  if (!aud.includes(env.ACCESS_AUD) || !(payload.exp > now) || (payload.nbf && payload.nbf > now + 60)) return null;
  if (payload.iss && payload.iss !== `https://${env.ACCESS_TEAM}.cloudflareaccess.com`) return null;
  return typeof payload.email === "string" ? payload.email.toLowerCase() : null;
}

// /api/... (+ query) -> data file path inside the viewer's scope, or null.
function dataPath(url, viewer) {
  const p = url.pathname;
  if (!/^\/api(\/[A-Za-z0-9_-]+)+$/.test(p)) return null;
  const parts = p.split("/").slice(2); // after "api"
  const self = viewer === "manager" ? null : viewer;
  const scope = self ? `e/${self}` : "m";
  if (self && ["members", "reviews"].includes(parts[0]) && parts[1] !== self) return null;
  if (parts[0] === "members" && parts[2] === "day" && parts.length === 4) {
    if (self && parts[1] !== self) return null;
    return /^\d{4}-\d{2}-\d{2}$/.test(parts[3]) ? `day/${parts[1]}/${parts[3]}` : null;
  }
  let rel = parts.join("/");
  if (parts[0] === "members" && parts[2] === "range" && parts.length === 3) {
    const s = url.searchParams.get("start") || "", e = url.searchParams.get("end") || "";
    if (!/^\d{4}-\d{2}-\d{2}$/.test(s) || !/^\d{4}-\d{2}-\d{2}$/.test(e)) return null;
    rel += `/${s}_${e}`;
  }
  if (parts[0] === "members" && parts[2] === "evidence" && parts.length === 3) {
    const c = url.searchParams.get("cycle") || "";
    if (!/^\d{4}-H[12]$/.test(c)) return null;
    rel += `/${c}`;
  }
  return `${scope}/api/${rel}`;
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    let email;
    try { email = await accessEmail(req, env); } catch { return text("Sign-in check failed. Try again.", 503); }
    if (!email) return text("Sign in through Cloudflare Access.", 401);
    const viewer = (env.VIEWERS || {})[email];
    if (!viewer) return text(`${email} has no access to Team Review.`, 403);

    if (url.pathname.startsWith("/_data")) return text("Not found", 404);
    if (url.pathname.startsWith("/api/")) {
      if (req.method !== "GET") return new Response(JSON.stringify({ detail: "This copy is read-only." }), { status: 405, headers: { ...JSON_HEADERS, ...SECURITY } });
      const rel = dataPath(url, viewer);
      if (!rel) return new Response(JSON.stringify({ detail: "Not available in the published copy." }), { status: 404, headers: { ...JSON_HEADERS, ...SECURITY } });
      const r = await env.ASSETS.fetch(new Request(new URL(`/_data/${rel}.json`, url.origin)));
      if (!r.ok) return new Response(JSON.stringify({ detail: "Not available in the published copy." }), { status: 404, headers: { ...JSON_HEADERS, ...SECURITY } });
      return new Response(r.body, { headers: { ...JSON_HEADERS, ...SECURITY } });
    }
    if (req.method !== "GET" && req.method !== "HEAD") return text("Method not allowed", 405);
    const r = await env.ASSETS.fetch(req);
    const out = new Response(r.body, r);
    for (const [k, v] of Object.entries(SECURITY)) out.headers.set(k, v);
    out.headers.set("cache-control", "private, no-cache");
    return out;
  },
};
