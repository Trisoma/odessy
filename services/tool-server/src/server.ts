import { randomUUID, timingSafeEqual } from "node:crypto";
import { realpathSync } from "node:fs";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { isInitializeRequest } from "@modelcontextprotocol/sdk/types.js";

import {
  filesystemWriteInputSchema,
  filesystemWriteTool,
  findInputSchema,
  findProjectTool,
  gitChangedFiles,
  gitChangedFilesInputSchema,
  gitDiff,
  gitDiffInputSchema,
  gitLog,
  gitLogInputSchema,
  gitShow,
  gitShowInputSchema,
  gitStatus,
  grepInputSchema,
  grepProjectTool,
  laptopTerminalRun,
  laptopTerminalRunInputSchema,
  listDirectoryTool,
  listInputSchema,
  logAppendInputSchema,
  logAppendTool,
  readFileTool,
  readInputSchema,
} from "./tools/index.js";
import { createWorkspaceGuard } from "./workspace/path-guard.js";
import { redactResult } from "./output/prepare.js";
import { resolveHostConfinement } from "./execution/seam.js";
import { defaultExecutionProviders } from "./execution/providers/index.js";
import { withUnconfinedFallback, type ProviderRegistry } from "./execution/registry.js";

const workspaceRoot = process.env.ODESSY_WORKSPACE_ROOT || process.cwd();

export type HttpSessionMode = "hybrid" | "stateful" | "stateless";

export const DEFAULT_HTTP_SESSION_MODE: HttpSessionMode = "hybrid";
export const DEFAULT_SESSION_TTL_MS = 15 * 60 * 1000;
export const DEFAULT_MAX_SESSIONS = 128;

export function resolveHttpSessionMode(raw?: string): HttpSessionMode {
  const normalized = (raw ?? "").trim().toLowerCase();
  if (!normalized) return DEFAULT_HTTP_SESSION_MODE;
  if (normalized === "hybrid" || normalized === "stateful" || normalized === "stateless") {
    return normalized;
  }
  throw new Error(
    `Invalid ODESSY_MCP_HTTP_MODE=${JSON.stringify(raw)}; expected 'hybrid', 'stateful', or 'stateless'`,
  );
}

export function resolvePositiveInt(raw: string | undefined, fallback: number, name: string): number {
  if (raw === undefined || raw.trim() === "") return fallback;
  const parsed = Number.parseInt(raw.trim(), 10);
  if (!Number.isFinite(parsed) || parsed < 1 || String(parsed) !== raw.trim()) {
    throw new Error(`Invalid ${name}=${JSON.stringify(raw)}; expected a positive integer`);
  }
  return parsed;
}

/**
 * The host's execution targets, as a registry.
 *
 * Built once and cached: provider selection reads *host facts*, which discovery
 * gathers by probing (and on Windows, by running the confinement runner once), so it
 * must not be redone per call. The registry is what makes selection a fact about this
 * host rather than a guess.
 */
let executionRegistry: ProviderRegistry | undefined;

function executionProviders(): ProviderRegistry {
  executionRegistry ??= withUnconfinedFallback(defaultExecutionProviders());
  return executionRegistry;
}

/**
 * The name the command tool is registered under.
 *
 * In the two-machine (`split`) deployment this server runs on the laptop and the
 * Jetson has its own `terminal.run`, so this one is `laptop.terminal.run`. In the
 * `single` deployment the Python runtime starts this server on the same computer and
 * leaves `terminal.run` to it, so commands get this side's confinement backends
 * (the Python side has none on Windows). The handler is the same either way.
 */
function terminalToolName(env: NodeJS.ProcessEnv = process.env): string {
  return env.ODESSY_DEPLOYMENT?.trim().toLowerCase() === "single"
    ? "terminal.run"
    : "laptop.terminal.run";
}

type StructuredResult = Record<string, unknown>;

function resultPayload(result: object) {
  // The last boundary before the result leaves this process. Each tool already
  // redacts what it returns; doing it again here is idempotent and makes the
  // guarantee independent of every future tool remembering to call it.
  const structuredContent: StructuredResult = redactResult({ ...result });
  return {
    content: [{ type: "text" as const, text: JSON.stringify(structuredContent) }],
    structuredContent,
  };
}

/**
 * Build the tool server.
 *
 * `registry` is injectable so a test can pin the provider set. Production uses the
 * host's real providers.
 *
 * The terminal tool resolves its confinement **per call** from the `mode` the authority
 * layer sent with that call, rather than from a single confinement fixed at startup —
 * because the mode is a property of the action, not of the host. The host does not
 * choose it; it selects a provider that satisfies it, and throws when none does.
 */
export function buildServer(registry?: ProviderRegistry): McpServer {
  const guard = createWorkspaceGuard(workspaceRoot);
  const providers = registry ?? executionProviders();
  const server = new McpServer({
    name: "odessy-tool-server",
    version: "0.1.0",
  });

  server.registerTool(
    "filesystem.read",
    {
      title: "Read File",
      description: "Read a regular text file inside the Odessy workspace.",
      inputSchema: readInputSchema,
    },
    async (input) => resultPayload(await readFileTool(guard, input)),
  );

  server.registerTool(
    "filesystem.list",
    {
      title: "List Directory",
      description: "List directory entries inside the Odessy workspace.",
      inputSchema: listInputSchema,
    },
    async (input) => resultPayload(await listDirectoryTool(guard, input)),
  );

  server.registerTool(
    "project.find",
    {
      title: "Find Files",
      description: "Find file names inside the Odessy workspace.",
      inputSchema: findInputSchema,
    },
    async (input) => resultPayload(await findProjectTool(guard, input)),
  );

  server.registerTool(
    "project.grep",
    {
      title: "Grep Project",
      description: "Search file contents inside the Odessy workspace.",
      inputSchema: grepInputSchema,
    },
    async (input) => resultPayload(await grepProjectTool(guard, input)),
  );

  server.registerTool(
    "git.status",
    {
      title: "Git Status",
      description: "Return fixed-argv git status output.",
      inputSchema: {},
    },
    async () => resultPayload(await gitStatus(guard)),
  );

  server.registerTool(
    "git.diff",
    {
      title: "Git Diff",
      description: "Return working or cached git diff using fixed argv.",
      inputSchema: gitDiffInputSchema,
    },
    async (input) => resultPayload(await gitDiff(guard, input)),
  );

  server.registerTool(
    "git.changed_files",
    {
      title: "Git Changed Files",
      description: "Return changed files using fixed git diff argv.",
      inputSchema: gitChangedFilesInputSchema,
    },
    async (input) => resultPayload(await gitChangedFiles(guard, input)),
  );

  server.registerTool(
    "git.log",
    {
      title: "Git Log",
      description: "Return recent commit summaries using fixed argv.",
      inputSchema: gitLogInputSchema,
    },
    async (input) => resultPayload(await gitLog(guard, input)),
  );

  server.registerTool(
    "git.show",
    {
      title: "Git Show",
      description: "Return one commit's message, changed files and diff using fixed argv.",
      inputSchema: gitShowInputSchema,
    },
    async (input) => resultPayload(await gitShow(guard, input)),
  );

  server.registerTool(
    terminalToolName(),
    {
      title: "Terminal Run",
      description: "Run a command on this computer in the Odessy workspace.",
      inputSchema: laptopTerminalRunInputSchema,
    },
    async (input) => {
      // No requirement means the caller expressed none: run unconfined and SAY so. A
      // requirement means the authority layer decided it, so this side selects a
      // provider for it and fails closed when none satisfies it. The requirement is
      // never inferred from the mode -- see `resolveHostConfinement`.
      const confinement = resolveHostConfinement(input, guard.root, providers);
      return resultPayload(await laptopTerminalRun(guard, input, confinement));
    },
  );

  server.registerTool(
    "filesystem.write",
    {
      title: "Write File",
      description: "Write content to a file inside the Odessy workspace.",
      inputSchema: filesystemWriteInputSchema,
    },
    async (input) => resultPayload(await filesystemWriteTool(guard, input)),
  );

  server.registerTool(
    "log.append",
    {
      title: "Append Log",
      description: "Append a line to the internal Odessy log at .odessy/logs/odessy.log.",
      inputSchema: logAppendInputSchema,
    },
    async (input) => resultPayload(await logAppendTool(guard, input)),
  );

  return server;
}

async function readJsonBody(request: IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = [];
  for await (const chunk of request) {
    chunks.push(typeof chunk === "string" ? Buffer.from(chunk) : chunk);
  }
  if (chunks.length === 0) {
    return undefined;
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

/**
 * Constant-time comparison for the execution credential: the tool surface must not
 * reveal its secret through response timing.
 */
function credentialMatches(supplied: string | string[] | undefined, expected: string): boolean {
  const value = Array.isArray(supplied) ? supplied[0] : supplied;
  const prefix = "Bearer ";
  if (typeof value !== "string" || !value.startsWith(prefix)) return false;
  const given = Buffer.from(value.slice(prefix.length), "utf8");
  const wanted = Buffer.from(expected, "utf8");
  return given.length === wanted.length && timingSafeEqual(given, wanted);
}

interface SessionRecord {
  transport: StreamableHTTPServerTransport;
  mcpServer: McpServer;
  lastSeen: number;
}

export interface HttpServerOptions {
  host?: string;
  port?: number;
  executionToken?: string;
  mode?: HttpSessionMode;
  sessionTtlMs?: number;
  maxSessions?: number;
  registry?: ProviderRegistry;
  now?: () => number;
}

export interface RunningHttpServer {
  server: Server;
  host: string;
  port: number;
  url: string;
  mode: HttpSessionMode;
  activeSessions: () => number;
  sweepExpired: () => Promise<number>;
  close: () => Promise<void>;
}

async function handleStatelessRequest(
  request: IncomingMessage,
  response: ServerResponse,
  body: unknown,
  registry?: ProviderRegistry,
): Promise<void> {
  if (request.method !== "POST") {
    response.writeHead(405, { Allow: "POST", "Content-Type": "text/plain; charset=utf-8" });
    response.end("Method not allowed in stateless MCP mode");
    return;
  }
  const ephemeralTransport = new StreamableHTTPServerTransport({
    sessionIdGenerator: undefined,
  });
  const mcpServer = buildServer(registry);
  let closed = false;
  const cleanup = () => {
    if (closed) return;
    closed = true;
    void Promise.allSettled([ephemeralTransport.close(), mcpServer.close()]);
  };
  response.once("close", cleanup);
  try {
    await mcpServer.connect(ephemeralTransport);
    await ephemeralTransport.handleRequest(request, response, body);
  } catch (error) {
    cleanup();
    throw error;
  }
}

export async function startHttpServer(options: HttpServerOptions = {}): Promise<RunningHttpServer> {
  const host = options.host ?? (process.env.ODESSY_MCP_HOST || "127.0.0.1");
  const port = options.port ?? Number.parseInt(process.env.ODESSY_MCP_PORT || "8765", 10);
  const mode = options.mode ?? resolveHttpSessionMode(process.env.ODESSY_MCP_HTTP_MODE);
  const sessionTtlMs =
    options.sessionTtlMs ??
    resolvePositiveInt(process.env.ODESSY_MCP_SESSION_TTL_MS, DEFAULT_SESSION_TTL_MS, "ODESSY_MCP_SESSION_TTL_MS");
  const maxSessions =
    options.maxSessions ??
    resolvePositiveInt(process.env.ODESSY_MCP_MAX_SESSIONS, DEFAULT_MAX_SESSIONS, "ODESSY_MCP_MAX_SESSIONS");
  // Set only when this server is hosted for a paired coordinator. A loopback-only
  // server leaves it unset; an accepted pairing starts it with a credential, so a
  // caller that cannot present it learns nothing -- not even the tool list.
  const executionToken = (options.executionToken ?? process.env.ODESSY_MCP_TOKEN ?? "").trim();
  const now = options.now ?? (() => Date.now());
  const sessions = new Map<string, SessionRecord>();
  const state = { pendingInitializations: 0, closing: false };

  async function sweepExpired(): Promise<number> {
    if (sessions.size === 0) return 0;
    const cutoff = now() - sessionTtlMs;
    const expired: Array<[string, SessionRecord]> = [];
    for (const [id, record] of sessions.entries()) {
      if (record.lastSeen <= cutoff) {
        expired.push([id, record]);
      }
    }
    for (const [id, record] of expired) {
      sessions.delete(id);
      await Promise.allSettled([record.transport.close(), record.mcpServer.close()]);
    }
    return expired.length;
  }

  const sweepIntervalMs = Math.max(1_000, Math.min(sessionTtlMs, 60_000));
  const sweepTimer = setInterval(() => {
    void sweepExpired();
  }, sweepIntervalMs);
  sweepTimer.unref();

  const httpServer = createServer(async (request: IncomingMessage, response: ServerResponse) => {
    try {
      if (executionToken && !credentialMatches(request.headers.authorization, executionToken)) {
        // Consume the body first: rejecting a request the peer is still writing
        // resets the socket instead of returning a clean 401.
        request.resume();
        response.writeHead(401, { "WWW-Authenticate": "Bearer", Connection: "close" }).end();
        return;
      }
      const url = new URL(request.url || "/", `http://${request.headers.host || host}`);
      if (url.pathname !== "/mcp") {
        response.writeHead(404).end("Not found");
        return;
      }

      await sweepExpired();

      const body = request.method === "POST" ? await readJsonBody(request) : undefined;
      if (state.closing) {
        response.writeHead(503, { "Content-Type": "text/plain; charset=utf-8" }).end("Server is shutting down");
        return;
      }

      if (mode === "stateless") {
        await handleStatelessRequest(request, response, body, options.registry);
        return;
      }

      const sessionId = request.headers["mcp-session-id"];
      const sessionKey = Array.isArray(sessionId) ? sessionId[0] : sessionId;

      if (sessionKey) {
        const record = sessions.get(sessionKey);
        if (!record) {
          response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" }).end("Unknown or expired MCP session");
          return;
        }
        record.lastSeen = now();
        await record.transport.handleRequest(request, response, body);
        return;
      }

      if (request.method === "POST" && isInitializeRequest(body as any)) {
        if (sessions.size + state.pendingInitializations >= maxSessions) {
          response
            .writeHead(503, { "Content-Type": "text/plain; charset=utf-8" })
            .end("Too many active MCP sessions");
          return;
        }
        state.pendingInitializations += 1;
        let reserved = true;
        const releaseReservation = () => {
          if (reserved) {
            reserved = false;
            state.pendingInitializations = Math.max(0, state.pendingInitializations - 1);
          }
        };
        const mcpServer = buildServer(options.registry);
        let sessionTransport: StreamableHTTPServerTransport;
        sessionTransport = new StreamableHTTPServerTransport({
          sessionIdGenerator: () => randomUUID(),
          onsessioninitialized: (newSessionId: string) => {
            releaseReservation();
            if (state.closing) {
              void Promise.allSettled([sessionTransport.close(), mcpServer.close()]);
              return;
            }
            sessions.set(newSessionId, {
              transport: sessionTransport,
              mcpServer,
              lastSeen: now(),
            });
          },
        });
        sessionTransport.onclose = () => {
          if (sessionTransport.sessionId) {
            sessions.delete(sessionTransport.sessionId);
          }
          void mcpServer.close();
        };
        try {
          await mcpServer.connect(sessionTransport);
          await sessionTransport.handleRequest(request, response, body);
        } finally {
          releaseReservation();
        }
        return;
      }

      if (mode === "hybrid" && request.method === "POST") {
        await handleStatelessRequest(request, response, body, options.registry);
        return;
      }

      response.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" }).end("Missing or invalid MCP session");
    } catch {
      if (!response.headersSent) {
        response.writeHead(500, { "Content-Type": "text/plain; charset=utf-8", "X-Content-Type-Options": "nosniff" });
      }
      response.end("Internal server error");
    }
  });

  await new Promise<void>((resolve) => {
    httpServer.listen(port, host, resolve);
  });
  const address = httpServer.address();
  const actualPort = typeof address === "object" && address !== null ? address.port : port;
  const url = `http://${host}:${actualPort}/mcp`;

  return {
    server: httpServer,
    host,
    port: actualPort,
    url,
    mode,
    activeSessions: () => sessions.size,
    sweepExpired,
    close: async () => {
      state.closing = true;
      clearInterval(sweepTimer);
      const entries = Array.from(sessions.values());
      sessions.clear();
      await Promise.allSettled(
        entries.flatMap((entry) => [entry.transport.close(), entry.mcpServer.close()]),
      );
      await new Promise<void>((resolve, reject) => {
        httpServer.close((error) => (error ? reject(error) : resolve()));
      });
    },
  };
}

async function runHttpServer(): Promise<void> {
  const running = await startHttpServer();
  process.stderr.write(`Odessy MCP HTTP server (${running.mode}) listening on ${running.url}\n`);
}

function isMainModule(): boolean {
  if (!process.argv[1]) return false;
  try {
    return realpathSync(fileURLToPath(import.meta.url)) === realpathSync(path.resolve(process.argv[1]));
  } catch {
    return false;
  }
}

if (isMainModule()) {
  if (process.argv.includes("--http") || process.env.ODESSY_MCP_TRANSPORT === "http") {
    await runHttpServer();
  } else {
    await buildServer().connect(new StdioServerTransport());
  }
}
