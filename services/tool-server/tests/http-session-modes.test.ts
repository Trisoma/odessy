import assert from "node:assert/strict";
import test from "node:test";

import {
  DEFAULT_HTTP_SESSION_MODE,
  resolveHttpSessionMode,
  resolvePositiveInt,
  startHttpServer,
} from "../src/server.js";

const MCP_HEADERS = {
  "Content-Type": "application/json",
  Accept: "application/json, text/event-stream",
};

const INITIALIZE_BODY = {
  jsonrpc: "2.0",
  id: 1,
  method: "initialize",
  params: {
    protocolVersion: "2025-03-26",
    capabilities: {},
    clientInfo: { name: "odessy-test", version: "0.1.0" },
  },
};

const LIST_TOOLS_BODY = {
  jsonrpc: "2.0",
  id: 2,
  method: "tools/list",
  params: {},
};

test("resolveHttpSessionMode defaults to hybrid and rejects invalid modes", () => {
  assert.equal(resolveHttpSessionMode(undefined), DEFAULT_HTTP_SESSION_MODE);
  assert.equal(resolveHttpSessionMode(""), "hybrid");
  assert.equal(resolveHttpSessionMode("STATEFUL"), "stateful");
  assert.equal(resolveHttpSessionMode("stateless"), "stateless");
  assert.throws(() => resolveHttpSessionMode("forever"), /Invalid ODESSY_MCP_HTTP_MODE/);
});

test("resolvePositiveInt parses positive integers and rejects invalid values", () => {
  assert.equal(resolvePositiveInt(undefined, 42, "TEST"), 42);
  assert.equal(resolvePositiveInt("100", 42, "TEST"), 100);
  assert.throws(() => resolvePositiveInt("0", 42, "TEST"), /Invalid TEST/);
  assert.throws(() => resolvePositiveInt("-5", 42, "TEST"), /Invalid TEST/);
  assert.throws(() => resolvePositiveInt("abc", 42, "TEST"), /Invalid TEST/);
});

test("hybrid mode serves both stateful sessions and stateless requests", async (t) => {
  const running = await startHttpServer({ host: "127.0.0.1", port: 0, executionToken: "", mode: "hybrid" });
  t.after(async () => {
    await running.close();
  });

  // 1. Stateless POST without mcp-session-id succeeds and leaves 0 stored sessions.
  const statelessResp = await fetch(running.url, {
    method: "POST",
    headers: MCP_HEADERS,
    body: JSON.stringify(LIST_TOOLS_BODY),
  });
  assert.equal(statelessResp.status, 200);
  assert.equal(statelessResp.headers.get("mcp-session-id"), null);
  const statelessText = await statelessResp.text();
  assert.match(statelessText, /filesystem\.read/);
  assert.equal(running.activeSessions(), 0);

  // 2. Stateful initialize creates a tracked session that serves subsequent calls.
  const initResp = await fetch(running.url, {
    method: "POST",
    headers: MCP_HEADERS,
    body: JSON.stringify(INITIALIZE_BODY),
  });
  assert.equal(initResp.status, 200);
  const sessionId = initResp.headers.get("mcp-session-id");
  assert.ok(sessionId, "expected mcp-session-id header on stateful initialize");
  assert.equal(running.activeSessions(), 1);

  const listResp = await fetch(running.url, {
    method: "POST",
    headers: { ...MCP_HEADERS, "mcp-session-id": sessionId },
    body: JSON.stringify(LIST_TOOLS_BODY),
  });
  assert.equal(listResp.status, 200);
  assert.match(await listResp.text(), /filesystem\.read/);

  // 3. DELETE terminates and removes the stateful session.
  const deleteResp = await fetch(running.url, {
    method: "DELETE",
    headers: { "mcp-session-id": sessionId },
  });
  assert.ok(deleteResp.status === 200 || deleteResp.status === 204);
  assert.equal(running.activeSessions(), 0);
});

test("stateful mode rejects sessionless non-initialize requests, enforces maxSessions and sweeps TTL", async (t) => {
  let clock = 1_000;
  const running = await startHttpServer({
    host: "127.0.0.1",
    port: 0,
    executionToken: "",
    mode: "stateful",
    sessionTtlMs: 5_000,
    maxSessions: 1,
    now: () => clock,
  });
  t.after(async () => {
    await running.close();
  });

  // Sessionless non-initialize POST is rejected with 400 in strict stateful mode.
  const missingResp = await fetch(running.url, {
    method: "POST",
    headers: MCP_HEADERS,
    body: JSON.stringify(LIST_TOOLS_BODY),
  });
  assert.equal(missingResp.status, 400);

  // First stateful session succeeds.
  const init1 = await fetch(running.url, {
    method: "POST",
    headers: MCP_HEADERS,
    body: JSON.stringify(INITIALIZE_BODY),
  });
  assert.equal(init1.status, 200);
  const sessionId = init1.headers.get("mcp-session-id");
  assert.ok(sessionId);
  assert.equal(running.activeSessions(), 1);

  // Second concurrent session exceeds maxSessions -> 503.
  const init2 = await fetch(running.url, {
    method: "POST",
    headers: MCP_HEADERS,
    body: JSON.stringify(INITIALIZE_BODY),
  });
  assert.equal(init2.status, 503);

  // Advance clock past TTL -> sweep removes session and stale ID returns 404.
  clock += 6_000;
  assert.equal(await running.sweepExpired(), 1);
  assert.equal(running.activeSessions(), 0);

  const staleResp = await fetch(running.url, {
    method: "POST",
    headers: { ...MCP_HEADERS, "mcp-session-id": sessionId },
    body: JSON.stringify(LIST_TOOLS_BODY),
  });
  assert.equal(staleResp.status, 404);
});

test("stateless mode never stores sessions and rejects non-POST methods with 405", async (t) => {
  const running = await startHttpServer({ host: "127.0.0.1", port: 0, executionToken: "", mode: "stateless" });
  t.after(async () => {
    await running.close();
  });

  const initResp = await fetch(running.url, {
    method: "POST",
    headers: MCP_HEADERS,
    body: JSON.stringify(INITIALIZE_BODY),
  });
  assert.equal(initResp.status, 200);
  assert.equal(initResp.headers.get("mcp-session-id"), null);
  assert.equal(running.activeSessions(), 0);

  const getResp = await fetch(running.url, { method: "GET" });
  assert.equal(getResp.status, 405);
});
