import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const source = readFileSync(new URL("../cloudflare/worker.js", import.meta.url), "utf8");
const dataUrl = "data:text/javascript;base64," + Buffer.from(source).toString("base64");
const worker = (await import(dataUrl)).default;

class MemoryKV {
  constructor() { this.values = new Map(); }
  async get(key, type) {
    if (!this.values.has(key)) return null;
    const value = this.values.get(key);
    return type === "json" ? JSON.parse(value) : value;
  }
  async put(key, value) { this.values.set(key, String(value)); }
}

const env = {
  SNAPSHOT: new MemoryKV(),
  PUBLISH_TOKEN: "publish-secret",
  MOBILE_PASSWORD: "correct horse battery staple",
  SESSION_SECRET: "session-secret",
};
const base = "https://finance.test";

function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  let body = options.body;
  if (body !== undefined && !headers.has("content-type")) {
    headers.set("content-type", "application/x-www-form-urlencoded");
  }
  return new Request(base + path, {
    method: options.method || "GET",
    headers,
    body,
    redirect: "manual",
  });
}

async function call(path, options = {}, targetEnv = env) {
  return worker.fetch(request(path, options), targetEnv);
}

let checks = 0;
function check(name, condition, detail = "") {
  checks += 1;
  if (!condition) {
    console.error(`  ${name}: FAILED${detail ? " (" + detail + ")" : ""}`);
    process.exitCode = 1;
  } else {
    console.log(`  ${name}: ok`);
  }
}

const health = await call("/health");
check("worker health stays public", health.status === 200
  && (await health.json()).ok === true);

const root = await call("/");
check("unauthenticated mobile root redirects to login",
  root.status === 302 && root.headers.get("location") === "/login");

const loginPage = await call("/login");
const loginBody = await loginPage.text();
check("login page is public and asks for the password",
  loginPage.status === 200
  && loginBody.includes('action="/login"')
  && loginBody.includes('type="password"')
  && !loginBody.includes("mobile:latest"));

const wrong = await call("/login", {
  method: "POST",
  body: new URLSearchParams({ password: "wrong" }).toString(),
});
check("wrong password is rejected without a cookie",
  wrong.status === 401 && !wrong.headers.get("set-cookie"));

const good = await call("/login", {
  method: "POST",
  body: new URLSearchParams({ password: env.MOBILE_PASSWORD }).toString(),
});
const setCookie = good.headers.get("set-cookie") || "";
const match = setCookie.match(/fin_session=([^;]+)/);
const cookie = match ? "fin_session=" + match[1] : "";
check("correct password sets a protected session cookie",
  good.status === 303 && good.headers.get("location") === "/"
  && setCookie.includes("HttpOnly") && setCookie.includes("Secure")
  && setCookie.includes("SameSite=Lax") && cookie.length > 20,
  setCookie);

const tampered = await call("/", {
  headers: { cookie: cookie.slice(0, -1) + (cookie.endsWith("a") ? "b" : "a") },
});
check("tampered session cookie is rejected",
  tampered.status === 302 && tampered.headers.get("location") === "/login");

const empty = await call("/", { headers: { cookie } });
check("authenticated app explains when no snapshot was published",
  empty.status === 503 && (await empty.text()).includes("finance mobile publish"));

const mobileHtml = "<!DOCTYPE html><html lang=\"pt-BR\"><body><h1>Minhas Finanças</h1></body></html>";
const noToken = await call("/publish/mobile", {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify({ version: 2, html: mobileHtml }),
});
check("mobile publish requires the bearer token", noToken.status === 403);

const published = await call("/publish/mobile", {
  method: "POST",
  headers: {
    "content-type": "application/json",
    authorization: "Bearer " + env.PUBLISH_TOKEN,
  },
  body: JSON.stringify({
    version: 2,
    generated_at: "2026-12-29T15:00:00+00:00",
    html: mobileHtml,
  }),
});
check("mobile snapshot is stored with the bearer token",
  published.status === 200 && (await published.json()).ok === true
  && env.SNAPSHOT.values.has("mobile:latest"));

const badShape = await call("/publish/mobile", {
  method: "POST",
  headers: {
    "content-type": "application/json",
    authorization: "Bearer " + env.PUBLISH_TOKEN,
  },
  body: JSON.stringify({ version: 2, html: "<script>alert(1)</script>" }),
});
check("mobile publish rejects a page that is not an HTML document",
  badShape.status === 422);

const tooBig = await call("/publish/mobile", {
  method: "POST",
  headers: {
    "content-type": "application/json",
    authorization: "Bearer " + env.PUBLISH_TOKEN,
    "content-length": "999999",
  },
  body: "{}",
});
check("mobile publish rejects bodies over the size limit", tooBig.status === 413);

const app = await call("/", { headers: { cookie } });
const appBody = await app.text();
check("authenticated root serves the uploaded mobile page",
  app.status === 200 && appBody === mobileHtml
  && app.headers.get("cache-control") === "private, no-store"
  && (app.headers.get("content-security-policy") || "").includes("default-src 'none'")
  && app.headers.get("x-frame-options") === "DENY");

const manifest = await call("/manifest.webmanifest");
const manifestBody = await manifest.json();
check("PWA manifest is served",
  manifest.status === 200 && manifestBody.display === "standalone"
  && manifestBody.start_url === "/" && manifestBody.icons.length === 1);

const sw = await call("/sw.js");
const swBody = await sw.text();
check("service worker caches the app snapshot for offline use",
  sw.status === 200 && swBody.includes("finance-mobile-v1")
  && swBody.includes("caches.match('/')"));

const icon = await call("/icon.svg");
check("PWA icon is served", icon.status === 200
  && (icon.headers.get("content-type") || "").includes("image/svg+xml")
  && (await icon.text()).startsWith("<svg"));

const logout = await call("/logout", { method: "POST", headers: { cookie } });
check("logout clears the cookie and browser caches",
  logout.status === 303 && logout.headers.get("location") === "/login"
  && (logout.headers.get("set-cookie") || "").includes("Max-Age=0")
  && (logout.headers.get("clear-site-data") || "").includes("cookies"));

const unconfigured = await call("/login", {}, {
  SNAPSHOT: new MemoryKV(), PUBLISH_TOKEN: "x",
});
check("worker without MOBILE_PASSWORD refuses login setup",
  unconfigured.status === 503);

const summaryPublish = await call("/publish", {
  method: "POST",
  headers: {
    "content-type": "application/json",
    authorization: "Bearer " + env.PUBLISH_TOKEN,
  },
  body: JSON.stringify({ month: "2026-12", total_cents: 12345 }),
});
check("existing Telegram summary snapshot endpoint still works",
  summaryPublish.status === 200
  && JSON.parse(env.SNAPSHOT.values.get("latest")).total_cents === 12345);

console.log(`\nWorker checks: ${checks} passed`);
