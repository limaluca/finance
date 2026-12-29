/**
 * Always-on mobile app and Telegram answers for the finance app.
 *
 * The Mac uploads a small summary snapshot and a self-contained mobile HTML
 * snapshot to KV. The Worker serves the read-only mobile PWA behind a password
 * session and answers Telegram commands from the summary snapshot.
 *
 * Bindings (Settings → Variables):
 *   KV namespace  SNAPSHOT
 *   Secret        PUBLISH_TOKEN           shared with the Mac
 *   Secret        MOBILE_PASSWORD         password for the phone app
 *   Secret        SESSION_SECRET          signs HttpOnly session cookies
 *   Secret        TELEGRAM_BOT_TOKEN
 *   Secret        TELEGRAM_WEBHOOK_SECRET compared with Telegram's header
 *   Secret        TELEGRAM_CHAT_ID        only this chat gets answers
 */

const HELP = [
  "Comandos:",
  "/resumo — total do mês, comprometido e bancos",
  "/grafico — o cartão do mês",
  "/parcelas — próximos 6 meses e o que ainda falta",
  "/fatura [banco] — faturas por banco",
].join("\n");

const MONTHS = ["JAN", "FEV", "MAR", "ABR", "MAI", "JUN",
                "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"];

const MOBILE_MAX_BYTES = 900000;
const SESSION_COOKIE = "fin_session";
const SESSION_MAX_AGE = 60 * 60 * 24 * 30;
const MOBILE_CSP = "default-src 'none'; style-src 'unsafe-inline'; "
  + "script-src 'unsafe-inline'; img-src 'self' data:; font-src data:; "
  + "connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
  + "base-uri 'none'; form-action 'self'; frame-ancestors 'none'";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return json({ ok: true });
    if (url.pathname === "/publish") return publish(request, env);
    if (url.pathname === "/publish/mobile") return publishMobile(request, env);
    if (url.pathname === "/tg") return telegram(request, env);
    if (url.pathname === "/login") return login(request, env, url);
    if (url.pathname === "/logout") return logout(request, env);
    if (url.pathname === "/manifest.webmanifest") return manifest();
    if (url.pathname === "/sw.js") return serviceWorker();
    if (url.pathname === "/icon.svg") return icon();
    if (url.pathname === "/") return mobileApp(request, env);
    return new Response("not found", { status: 404, headers: securityHeaders() });
  },
};

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: securityHeaders({ "content-type": "application/json; charset=utf-8" }),
  });
}

function securityHeaders(extra = {}) {
  return {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    ...extra,
  };
}

function htmlResponse(body, status = 200, headers = {}) {
  return new Response(body, {
    status,
    headers: securityHeaders({
      "content-type": "text/html; charset=utf-8",
      "cache-control": "private, no-store",
      ...headers,
    }),
  });
}

function redirect(location, status = 302, extra = {}) {
  return new Response(null, {
    status,
    headers: securityHeaders({
      location,
      "cache-control": "no-store",
      ...extra,
    }),
  });
}

function getCookie(request, name) {
  const raw = request.headers.get("cookie") || "";
  for (const part of raw.split(";")) {
    const index = part.indexOf("=");
    if (index < 0) continue;
    if (part.slice(0, index).trim() === name) {
      return part.slice(index + 1).trim();
    }
  }
  return "";
}

function toHex(buffer) {
  return Array.from(new Uint8Array(buffer))
    .map((value) => value.toString(16).padStart(2, "0"))
    .join("");
}

function timingSafeEqual(left, right) {
  if (left.length !== right.length) return false;
  let diff = 0;
  for (let i = 0; i < left.length; i += 1) {
    diff |= left.charCodeAt(i) ^ right.charCodeAt(i);
  }
  return diff === 0;
}

async function hashText(value) {
  const digest = await crypto.subtle.digest(
    "SHA-256", new TextEncoder().encode(String(value)));
  return toHex(digest);
}

async function hmacHex(secret, value) {
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(String(secret)),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const signature = await crypto.subtle.sign(
    "HMAC", key, new TextEncoder().encode(String(value)));
  return toHex(signature);
}

function sessionKey(env) {
  return env.SESSION_SECRET || env.MOBILE_PASSWORD || "";
}

async function makeSession(env) {
  const expires = Math.floor(Date.now() / 1000) + SESSION_MAX_AGE;
  const signature = await hmacHex(sessionKey(env), "mobile-session:" + expires);
  return expires + "." + signature;
}

async function isAuthenticated(request, env) {
  if (!sessionKey(env)) return false;
  const token = getCookie(request, SESSION_COOKIE);
  const dot = token.indexOf(".");
  if (dot < 1) return false;
  const expires = token.slice(0, dot);
  const signature = token.slice(dot + 1);
  if (!/^[0-9]+$/.test(expires)) return false;
  if (Number(expires) <= Math.floor(Date.now() / 1000)) return false;
  const expected = await hmacHex(sessionKey(env), "mobile-session:" + expires);
  return timingSafeEqual(signature, expected);
}

function loginPage(error = "") {
  const message = error
    ? '<p class="error" role="alert">' + esc(error) + "</p>"
    : "";
  return `<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#A95332">
<meta name="robots" content="noindex, nofollow">
<title>Entrar · Minhas Finanças</title>
<style>
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  align-items: center; background: #EDE9E4; color: #3A2A21;
  display: flex; font-family: "Inter", "Avenir Next", "Segoe UI", sans-serif;
  justify-content: center; margin: 0; min-height: 100vh; padding: 20px;
}
main {
  background: #FAF7F3; border: 1px solid #DED5CB; border-radius: 22px;
  box-shadow: 0 18px 45px rgba(93, 51, 30, 0.12); max-width: 380px;
  padding: 28px 22px 24px; width: 100%;
}
.brand-row { align-items: center; display: flex; gap: 12px; margin-bottom: 10px; }
.mark {
  align-items: center; background: #A95332; border-radius: 14px; color: #FFF9F4;
  display: flex; flex: 0 0 auto; height: 40px; justify-content: center; width: 40px;
}
h1 { color: #4A2A1B; font-size: 24px; letter-spacing: -0.025em; margin: 0; }
p { color: #756354; font-size: 13px; line-height: 1.45; margin: 0 0 16px; }
.error {
  background: #F8E8E0; border: 1px solid #E4B7A5; border-radius: 12px;
  color: #A53A25; padding: 9px 11px;
}
label { color: #4A2A1B; display: block; font-size: 12px; font-weight: 600; margin-bottom: 6px; }
input {
  -webkit-appearance: none; appearance: none; background: #FFFDFB;
  border: 1px solid #D8CEC2; border-radius: 12px; color: #3A2A21;
  font: inherit; font-size: 16px; height: 46px; outline: none; padding: 0 12px; width: 100%;
}
input:focus { border-color: #A95332; box-shadow: 0 0 0 3px rgba(169, 83, 50, 0.14); }
button {
  background: #A95332; border: 1px solid #A95332; border-radius: 999px;
  color: #FFF9F4; cursor: pointer; font: inherit; font-size: 14px; font-weight: 600;
  height: 46px; margin-top: 12px; width: 100%;
}
button:hover { background: #8E4227; }
</style>
</head>
<body>
<main>
  <div class="brand-row">
    <span class="mark" aria-hidden="true">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor"
           stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
        <path d="M4 19h16"></path><path d="M7 16V10"></path><path d="M12 16V5"></path>
        <path d="M17 16v-4"></path><path d="M4 8l5-4 4 3 7-5"></path>
      </svg>
    </span>
    <h1>Minhas Finanças</h1>
  </div>
  <p>Digite a senha de acesso para abrir a cópia sincronizada do seu computador.</p>
  ${message}
  <form method="post" action="/login">
    <label for="password">Senha de acesso</label>
    <input id="password" name="password" type="password" autocomplete="current-password"
           required autofocus>
    <button type="submit">Entrar</button>
  </form>
</main>
</body>
</html>`;
}

function simplePage(title, message) {
  return `<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}</title>
<style>body{margin:0;padding:32px 20px;background:#EDE9E4;color:#3A2A21;
font-family:"Inter","Segoe UI",sans-serif;line-height:1.5}main{max-width:380px;margin:10vh auto;
background:#FAF7F3;border:1px solid #DED5CB;border-radius:20px;padding:22px}
h1{font-size:21px;color:#4A2A1B;margin:0 0 8px}p{margin:0;color:#756354;font-size:14px}</style>
</head><body><main><h1>${esc(title)}</h1><p>${esc(message)}</p></main></body></html>`;
}

async function login(request, env, url) {
  if (!env.MOBILE_PASSWORD) {
    return htmlResponse(loginPage(
      "Acesso ainda não configurado. Defina MOBILE_PASSWORD no Worker."), 503);
  }
  if (request.method === "GET") {
    if (await isAuthenticated(request, env)) return redirect("/");
    return htmlResponse(loginPage());
  }
  if (request.method !== "POST") {
    return new Response("method", { status: 405, headers: securityHeaders() });
  }
  let password = "";
  try {
    const form = new URLSearchParams(await request.text());
    password = form.get("password") || "";
  } catch (error) {
    return htmlResponse(loginPage("Não foi possível ler a senha."), 400);
  }
  const expected = await hashText(env.MOBILE_PASSWORD);
  const got = await hashText(password);
  if (!timingSafeEqual(expected, got)) {
    return htmlResponse(loginPage("Senha incorreta. Tente novamente."), 401);
  }
  const token = await makeSession(env);
  const secure = url.protocol === "https:" ? "; Secure" : "";
  return redirect("/", 303, {
    "Set-Cookie": `${SESSION_COOKIE}=${token}; Path=/; HttpOnly${secure}; SameSite=Lax; Max-Age=${SESSION_MAX_AGE}`,
  });
}

function logout(request, env) {
  if (request.method !== "POST") {
    return new Response("method", { status: 405, headers: securityHeaders() });
  }
  return redirect("/login", 303, {
    "Set-Cookie": `${SESSION_COOKIE}=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0`,
    "Clear-Site-Data": '"cache", "cookies"',
  });
}

async function mobileApp(request, env) {
  if (request.method !== "GET" && request.method !== "HEAD") {
    return new Response("method", { status: 405, headers: securityHeaders() });
  }
  if (!(await isAuthenticated(request, env))) return redirect("/login");
  let stored;
  try {
    stored = await env.SNAPSHOT.get("mobile:latest", "json");
  } catch (error) {
    stored = null;
  }
  if (!stored || !stored.html) {
    return htmlResponse(simplePage(
      "Ainda não há dados sincronizados",
      "No computador, rode finance mobile publish para enviar a primeira cópia."), 503);
  }
  return htmlResponse(request.method === "HEAD" ? null : stored.html, 200, {
    "Content-Security-Policy": MOBILE_CSP,
  });
}

async function publishMobile(request, env) {
  if (request.method !== "POST") {
    return new Response("method", { status: 405, headers: securityHeaders() });
  }
  const expected = "Bearer " + (env.PUBLISH_TOKEN || "");
  const got = request.headers.get("authorization") || "";
  if (!env.PUBLISH_TOKEN || !timingSafeEqual(got, expected)) {
    return new Response("forbidden", { status: 403, headers: securityHeaders() });
  }
  const length = Number(request.headers.get("content-length") || "0");
  if (length > MOBILE_MAX_BYTES) {
    return new Response("too large", { status: 413, headers: securityHeaders() });
  }
  const raw = await request.text();
  if (raw.length > MOBILE_MAX_BYTES) {
    return new Response("too large", { status: 413, headers: securityHeaders() });
  }
  let payload;
  try {
    payload = JSON.parse(raw);
  } catch (error) {
    return json({ error: "bad json" }, 400);
  }
  if (!payload || typeof payload.html !== "string"
      || !payload.html.trimStart().toLowerCase().startsWith("<!doctype html>")) {
    return json({ error: "bad mobile snapshot" }, 422);
  }
  if (payload.html.length > MOBILE_MAX_BYTES) {
    return new Response("too large", { status: 413, headers: securityHeaders() });
  }
  const stored = {
    version: Number(payload.version || 2),
    generated_at: String(payload.generated_at || new Date().toISOString()),
    html: payload.html,
  };
  await env.SNAPSHOT.put("mobile:latest", JSON.stringify(stored));
  return json({
    ok: true,
    version: stored.version,
    generated_at: stored.generated_at,
    bytes: stored.html.length,
  });
}

function manifest() {
  const body = {
    name: "Minhas Finanças",
    short_name: "Finanças",
    description: "Resumo financeiro pessoal sincronizado do computador.",
    lang: "pt-BR",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#EDE9E4",
    theme_color: "#A95332",
    orientation: "portrait-primary",
    icons: [{
      src: "/icon.svg",
      sizes: "any",
      type: "image/svg+xml",
      purpose: "any maskable",
    }],
  };
  return new Response(JSON.stringify(body), {
    headers: securityHeaders({
      "content-type": "application/manifest+json; charset=utf-8",
      "cache-control": "public, max-age=3600",
    }),
  });
}

function serviceWorker() {
  const script = `const CACHE = 'finance-mobile-v1';
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === '/') {
    event.respondWith(fetch(request).then((response) => {
      if (response && response.ok
          && new URL(response.url).pathname === '/'
          && (response.headers.get('content-type') || '').includes('text/html')) {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put('/', copy));
      }
      return response;
    }).catch(() => caches.match('/')));
    return;
  }
  if (url.pathname === '/manifest.webmanifest' || url.pathname === '/icon.svg') {
    event.respondWith(caches.match(request).then((cached) => cached || fetch(request)
      .then((response) => {
        if (response && response.ok) {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(request, copy));
        }
        return response;
      })));
  }
});`;
  return new Response(script, {
    headers: securityHeaders({
      "content-type": "application/javascript; charset=utf-8",
      "cache-control": "no-cache",
    }),
  });
}

function icon() {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
<rect width="512" height="512" rx="112" fill="#A95332"/>
<g transform="translate(80 80) scale(14.6667)" fill="none" stroke="#FFF9F4"
   stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
<path d="M4 19h16"/><path d="M7 16V10"/><path d="M12 16V5"/><path d="M17 16v-4"/>
<path d="M4 8l5-4 4 3 7-5"/>
</g></svg>`;
  return new Response(svg, {
    headers: securityHeaders({
      "content-type": "image/svg+xml; charset=utf-8",
      "cache-control": "public, max-age=86400",
    }),
  });
}

function brl(cents) {
  const value = Number(cents || 0) / 100;
  return "R$ " + value.toLocaleString("pt-BR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function esc(text) {
  return String(text == null ? "" : text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function pad(text, width) {
  const value = String(text);
  return value.length >= width ? value : value + " ".repeat(width - value.length);
}

function monthName(month) {
  const number = Number(String(month).slice(5, 7));
  return MONTHS[number - 1] || month;
}

async function publish(request, env) {
  if (request.method !== "POST") return new Response("method", { status: 405 });
  const expected = "Bearer " + (env.PUBLISH_TOKEN || "");
  const got = request.headers.get("authorization") || "";
  if (!env.PUBLISH_TOKEN || got !== expected) {
    return new Response("forbidden", { status: 403 });
  }
  const length = Number(request.headers.get("content-length") || "0");
  if (length > 64000) return new Response("too large", { status: 413 });

  let snapshot;
  try {
    snapshot = await request.json();
  } catch (error) {
    return new Response("bad json", { status: 400 });
  }
  if (!snapshot || !snapshot.month || typeof snapshot.total_cents !== "number") {
    return new Response("bad snapshot", { status: 422 });
  }
  snapshot.received_at = new Date().toISOString();
  await env.SNAPSHOT.put("latest", JSON.stringify(snapshot));
  return json({ ok: true, month: snapshot.month });
}

async function telegram(request, env) {
  if (request.method !== "POST") return new Response("method", { status: 405 });
  if (!env.TELEGRAM_WEBHOOK_SECRET) {
    return new Response("webhook secret not configured", { status: 500 });
  }
  const secret = request.headers.get("x-telegram-bot-api-secret-token");
  if (secret !== env.TELEGRAM_WEBHOOK_SECRET) {
    return new Response("forbidden", { status: 403 });
  }

  let update;
  try {
    update = await request.json();
  } catch (error) {
    return new Response("bad json", { status: 400 });
  }
  const message = update.message || update.edited_message;
  if (!message || !message.text) return new Response("ok");

  // One chat only. Anyone else gets silence, not numbers.
  if (String(message.chat.id) !== String(env.TELEGRAM_CHAT_ID)) {
    return new Response("ok");
  }

  const parts = message.text.trim().split(/\s+/);
  const command = parts[0].replace(/@.*$/, "").toLowerCase();
  const argument = parts.slice(1).join(" ").trim();

  if (command === "/start" || command === "/ajuda" || command === "/help") {
    await send(env, "sendMessage", { chat_id: message.chat.id, text: HELP });
    return new Response("ok");
  }

  const snapshot = await env.SNAPSHOT.get("latest", "json");
  if (!snapshot) {
    await send(env, "sendMessage", {
      chat_id: message.chat.id,
      text: "Ainda não há dados. Rode `finance publish` no Mac.",
      parse_mode: "Markdown",
    });
    return new Response("ok");
  }

  if (command === "/resumo") {
    await send(env, "sendMessage", {
      chat_id: message.chat.id,
      text: renderSummary(snapshot),
      parse_mode: "HTML",
      disable_web_page_preview: true,
    });
  } else if (command === "/grafico") {
    await sendChart(env, message.chat.id, snapshot);
  } else if (command === "/parcelas") {
    await send(env, "sendMessage", {
      chat_id: message.chat.id,
      text: renderMonths(snapshot),
      parse_mode: "HTML",
    });
  } else if (command === "/fatura") {
    await send(env, "sendMessage", {
      chat_id: message.chat.id,
      text: renderBanks(snapshot, argument),
      parse_mode: "HTML",
    });
  } else {
    await send(env, "sendMessage", {
      chat_id: message.chat.id,
      text: "Não conheço esse comando.\n\n" + HELP,
    });
  }
  return new Response("ok");
}

async function sendChart(env, chatId, snapshot) {
  const fileId = snapshot.photo_file_id;
  if (!fileId) {
    await send(env, "sendMessage", {
      chat_id: chatId,
      text: "Sem cartão ainda. Rode `finance publish` no Mac.",
      parse_mode: "Markdown",
    });
    return;
  }
  const result = await send(env, "sendPhoto", {
    chat_id: chatId,
    photo: fileId,
    caption: esc(snapshot.freshness || ""),
    parse_mode: "HTML",
  });
  if (result && result.ok === false) {
    await send(env, "sendMessage", {
      chat_id: chatId,
      text: "O cartão expirou no Telegram. Rode `finance publish --force` no Mac.",
    });
  }
}

function renderSummary(s) {
  const lines = [
    pad("TOTAL DO MES", 14) + brl(s.total_cents),
    pad("COMPROMETIDO", 14) + (s.percent == null ? "—" : s.percent + "%"),
    pad("AINDA A PAGAR", 14) + brl(s.pending_cents || 0),
    "",
    "BANCOS",
  ];
  for (const card of s.cards || []) {
    let line = pad(card.bank.toUpperCase(), 14) + brl(card.total_cents);
    if (card.count) line += "  " + card.count + " OPS";
    lines.push(line);
  }
  return "<b>RESUMO</b> — " + esc(s.month_label || s.month) + "\n"
    + "<pre>" + esc(lines.join("\n")) + "</pre>\n"
    + esc(s.freshness || "");
}

function renderMonths(s) {
  const lines = [];
  for (const row of s.months || []) {
    lines.push(
      pad(monthName(row.month), 4) + brl(row.cents)
      + "   resta " + brl(row.pending_cents || 0)
    );
  }
  lines.push("");
  lines.push(pad("AINDA A PAGAR", 14) + brl(s.pending_cents || 0));
  return "<b>PARCELAS</b>\n<pre>" + esc(lines.join("\n")) + "</pre>";
}

function renderBanks(s, argument) {
  const wanted = argument.trim().toLowerCase();
  const rows = (s.cards || []).filter((card) =>
    !wanted || card.bank.toLowerCase().includes(wanted));
  if (!rows.length) {
    return "Nenhum banco encontrado para \"" + esc(argument) + "\".";
  }
  const lines = rows.map((card) => {
    let line = pad(card.bank.toUpperCase(), 14) + brl(card.total_cents);
    if (card.count) line += "  " + card.count + " OPS";
    if (card.subscriptions_cents) {
      line += "  assin " + brl(card.subscriptions_cents);
    }
    return line;
  });
  return "<b>FATURAS</b> — " + esc(s.month_label || s.month) + "\n"
    + "<pre>" + esc(lines.join("\n")) + "</pre>";
}

async function send(env, method, payload) {
  const response = await fetch(
    "https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/" + method,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
  try {
    return await response.json();
  } catch (error) {
    return { ok: false };
  }
}
