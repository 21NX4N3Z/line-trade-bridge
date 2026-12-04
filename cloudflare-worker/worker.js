// line-bridge/cloudflare-worker/worker.js
// Deploy: wrangler deploy
// Bindings: D1 database = DB, HMAC_KEY=*** (wrangler secret put HMAC_KEY)

import { HmacSHA256 } from "crypto-js";

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname;

    // CORS for local testing
    if (request.method === "OPTIONS") {
      return corsResponse();
    }

    try {
      if (path === "/ingest" && request.method === "POST") {
        return await handleIngest(request, env);
      }
      if (path === "/poll" && request.method === "GET") {
        return await handlePoll(request, env);
      }
      if (path === "/health" && request.method === "GET") {
        return handleHealth(env);
      }
      if (path === "/stats" && request.method === "GET") {
        return handleStats(env);
      }
      return new Response("Not Found", { status: 404 });
    } catch (e) {
      console.error("Worker error:", e);
      return new Response("Internal Error", { status: 500 });
    }
  },
};

async function handleIngest(request, env) {
  const hmacKey = env.HMAC_KEY;
  if (!hmacKey) return json({ error: "HMAC_KEY not configured" }, 500);

  const signature = request.headers.get("X-Signature");
  const body = await request.arrayBuffer();
  const bodyText = new TextDecoder().decode(body);

  if (!verifyHmac(hmacKey, body, signature)) {
    return json({ error: "Invalid signature" }, 401);
  }

  let payload;
  try {
    payload = JSON.parse(bodyText);
  } catch {
    return json({ error: "Invalid JSON" }, 400);
  }

  // Validate required fields
  const { sender, text, group, ts, raw } = payload;
  if (!sender || !text || !ts) {
    return json({ error: "Missing required fields" }, 400);
  }

  // Insert into D1
  const stmt = env.DB.prepare(`
    INSERT INTO messages (sender, text, group_name, ts, raw, received_at)
    VALUES (?, ?, ?, ?, ?, datetime('now'))
  `);
  await stmt.bind(sender, text, group || "", ts, JSON.stringify(raw || {})).run();

  // Cleanup old (>7 days)
  await env.DB.prepare(`
    DELETE FROM messages WHERE received_at < datetime('now', '-7 days')
  `).run();

  return json({ ok: true });
}

async function handlePoll(request, env) {
  const hmacKey = env.HMAC_KEY;
  const url = new URL(request.url);
  const since = url.searchParams.get("since") || "0";
  const waitMs = parseInt(url.searchParams.get("wait") || "30000", 10);
  const limit = parseInt(url.searchParams.get("limit") || "100", 10);

  const signature = request.headers.get("X-Signature");
  const verifyBody = `poll:${since}:${waitMs}`;
  if (!verifyHmac(hmacKey, new TextEncoder().encode(verifyBody), signature)) {
    return json({ error: "Invalid signature" }, 401);
  }

  // Long-poll: wait for new messages
  const deadline = Date.now() + waitMs;
  let messages = [];

  while (Date.now() < deadline) {
    const stmt = env.DB.prepare(`
      SELECT sender, text, group_name as "group", ts, raw
      FROM messages
      WHERE ts > ?
      ORDER BY ts ASC
      LIMIT ?
    `);
    const result = await stmt.bind(since, limit).all();
    messages = result.results;

    if (messages.length > 0) break;

    // Wait 2s before retry
    await new Promise(r => setTimeout(r, 2000));
  }

  if (messages.length === 0) {
    return new Response(null, { status: 204 }); // No content
  }

  return json(messages);
}

function handleHealth(env) {
  return json({ 
    ok: true, 
    time: new Date().toISOString(),
    db: "connected"
  });
}

async function handleStats(env) {
  const count = await env.DB.prepare("SELECT COUNT(*) as c FROM messages").first();
  const latest = await env.DB.prepare("SELECT MAX(ts) as latest FROM messages").first();
  return json({ 
    message_count: count?.c || 0, 
    latest_ts: latest?.latest || null 
  });
}

function verifyHmac(key, body, signature) {
  if (!signature) return false;
  const expected = HmacSHA256(body, key).toString();
  return signature === expected;
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json", ...corsHeaders() }
  });
}

function corsResponse() {
  return new Response(null, { headers: corsHeaders() });
}

function corsHeaders() {
  return {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, X-Signature",
    "Access-Control-Max-Age": "86400",
  };
}