/**
 * Always-on Telegram answers for the finance app.
 *
 * The Mac uploads a small snapshot after each publish. This Worker stores it in
 * KV and answers Telegram commands from it, so the laptop can be asleep.
 *
 * Bindings (Settings → Variables):
 *   KV namespace  SNAPSHOT
 *   Secret        PUBLISH_TOKEN           shared with the Mac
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

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/health") return json({ ok: true });
    if (url.pathname === "/publish") return publish(request, env);
    if (url.pathname === "/tg") return telegram(request, env);
    return new Response("not found", { status: 404 });
  },
};

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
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
