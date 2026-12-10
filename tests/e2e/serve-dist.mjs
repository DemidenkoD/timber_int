#!/usr/bin/env node
/**
 * Static server for the production frontend build (`src/frontend/dist`).
 *
 * E2E runs against the artefact `npm run build` produces and the same-origin
 * `/api/v1` proxy to the local Compose API. Nothing is mocked: the browser
 * talks to the real FastAPI process and the real database.
 *
 * Environment:
 *   E2E_PORT        listen port (default 4173)
 *   E2E_API_TARGET  API origin to proxy `/api` to (default http://127.0.0.1:8000)
 *   E2E_DIST_DIR    build directory (default ../../src/frontend/dist)
 */
import { createReadStream, existsSync, statSync } from 'node:fs';
import { createServer, request as httpRequest } from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const port = Number(process.env.E2E_PORT ?? 4173);
const apiTarget = new URL(process.env.E2E_API_TARGET ?? 'http://127.0.0.1:8000');
const distDir = path.resolve(
  process.env.E2E_DIST_DIR ?? path.join(here, '../../src/frontend/dist'),
);

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.woff2': 'font/woff2',
  '.ico': 'image/x-icon',
  '.map': 'application/json; charset=utf-8',
};

function proxy(req, res) {
  const target = new URL(req.url, apiTarget);
  const headers = { ...req.headers, host: apiTarget.host };
  const upstream = httpRequest(
    {
      protocol: target.protocol,
      hostname: target.hostname,
      port: target.port,
      method: req.method,
      path: `${target.pathname}${target.search}`,
      headers,
    },
    (upstreamRes) => {
      const responseHeaders = { ...upstreamRes.headers };
      delete responseHeaders.connection;
      delete responseHeaders['transfer-encoding'];
      res.writeHead(upstreamRes.statusCode ?? 502, responseHeaders);
      upstreamRes.pipe(res);
    },
  );
  upstream.on('error', (error) => {
    res.writeHead(502, { 'content-type': 'application/json' });
    res.end(
      JSON.stringify({
        code: 'E2E_PROXY_ERROR',
        message: `API proxy failed: ${error.message}`,
      }),
    );
  });
  req.pipe(upstream);
}

function sendFile(res, filePath, status = 200) {
  const ext = path.extname(filePath).toLowerCase();
  res.writeHead(status, {
    'content-type': MIME[ext] ?? 'application/octet-stream',
    'cache-control': ext === '.html' ? 'no-store' : 'public, max-age=60',
  });
  createReadStream(filePath).pipe(res);
}

const server = createServer((req, res) => {
  const url = new URL(req.url ?? '/', `http://127.0.0.1:${port}`);
  if (url.pathname.startsWith('/api/')) {
    proxy(req, res);
    return;
  }
  const pathname = decodeURIComponent(url.pathname);
  const candidate = path.join(distDir, pathname);
  const inside = candidate.startsWith(distDir);
  if (inside && existsSync(candidate) && statSync(candidate).isFile()) {
    sendFile(res, candidate);
    return;
  }
  const index = path.join(distDir, 'index.html');
  if (existsSync(index)) {
    sendFile(res, index);
    return;
  }
  res.writeHead(500, { 'content-type': 'text/plain' });
  res.end(`No build at ${distDir}. Run "npm run build" in src/frontend first.\n`);
});

if (!existsSync(path.join(distDir, 'index.html'))) {
  console.error(
    `[serve-dist] missing ${path.join(distDir, 'index.html')}; run "npm run build" in src/frontend`,
  );
  process.exit(1);
}

server.listen(port, '127.0.0.1', () => {
  console.log(
    `[serve-dist] serving ${distDir} on http://127.0.0.1:${port} (API proxy -> ${apiTarget.origin})`,
  );
});

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    server.close(() => process.exit(0));
  });
}
