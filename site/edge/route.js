const PARTS_PER_READ = 24;
const STREAM_PARTS_PER_READ = 96;
const CACHE_PART_LIMIT = 1024;

function metadata(db, path) {
  return db.prepare("SELECT content_type, encoding, parts, etag FROM resources WHERE path = ?")
    .bind(path);
}

function parts(db, path, start, end) {
  return db.prepare(
    "SELECT body FROM resource_parts WHERE path = ? AND part >= ? AND part < ? ORDER BY part",
  ).bind(path, start, end);
}

async function lookup(db, path, loadBody) {
  if (!loadBody) return { resource: await metadata(db, path).first() };
  const [resources, initial] = await db.batch([metadata(db, path), parts(db, path, 0, PARTS_PER_READ)]);
  return { resource: resources.results[0], initial: initial.results };
}

function bodyStream(db, path, count, initial) {
  let offset = 0;
  return new ReadableStream({
    async pull(controller) {
      if (offset === count) {
        controller.close();
        return;
      }
      const end = Math.min(offset + (offset === 0 ? PARTS_PER_READ : STREAM_PARTS_PER_READ), count);
      const results = offset === 0 && initial ? initial : (await parts(db, path, offset, end).all()).results;
      if (results.length !== end - offset) throw new Error(`Incomplete dataset response for ${path}`);
      for (const { body } of results) controller.enqueue(Uint8Array.fromBase64(body));
      offset = end;
    },
  });
}

function redirect(url, path) {
  url.pathname = path;
  return Response.redirect(url, 308);
}

function cachedResponse(request, response) {
  const etag = response.headers.get("ETag");
  if (response.ok && request.headers.get("If-None-Match")?.split(/,\s*/).some(tag => tag === etag || tag === "*")) {
    return new Response(null, { status: 304, headers: response.headers });
  }
  if (request.method === "HEAD") return new Response(null, { status: response.status, headers: response.headers });
  return response;
}

export async function onRequest({ request, env, next, waitUntil }) {
  const url = new URL(request.url);
  let path = url.pathname;
  if (path.startsWith("/static/") || /^\/google[0-9a-f]+\.html$/.test(path)) return next();
  if (request.method !== "GET" && request.method !== "HEAD") {
    return new Response("Method not allowed", { status: 405, headers: { Allow: "GET, HEAD" } });
  }
  // Query strings are read by the existing browser UI. A deployment selects the dataset version.
  const cacheUrl = new URL(request.url);
  cacheUrl.search = "";
  cacheUrl.searchParams.set("release", `${env.DATASET_RELEASE}-${env.RENDER_VERSION}`);
  const cacheKey = new Request(cacheUrl);
  const cached = env.DATASET_RELEASE && await caches.default.match(cacheKey);
  if (cached) {
    const response = new Response(cached.body, cached);
    response.headers.set("X-NIRF-Cache", "HIT");
    return cachedResponse(request, response);
  }

  const started = performance.now();
  const loadBody = request.method !== "HEAD" && !request.headers.has("If-None-Match");
  const db = env.DATA.withSession();
  let { resource, initial } = await lookup(db, path, loadBody);
  const pageAlias = path.endsWith("/index.html") ||
    (!path.endsWith("/") && !path.startsWith("/data/") && !path.startsWith("/download/"));
  if (!resource && pageAlias) {
    const canonical = path.endsWith("/index.html") ? path.slice(0, -10) : `${path}/`;
    if (await metadata(db, canonical).first()) return redirect(url, canonical);
  }
  let status = 200;
  if (!resource) {
    if (path.startsWith("/data/") || path.startsWith("/download/")) return new Response("Not found", { status: 404 });
    path = "/404.html";
    ({ resource, initial } = await lookup(db, path, loadBody));
    status = 404;
  }
  if (!resource) return new Response("Not found", { status: 404 });

  const etag = `W/"${resource.etag}${resource.encoding === "template" ? `-${env.RENDER_VERSION}` : ""}"`;
  const headers = new Headers({ "Content-Type": resource.content_type, ETag: etag });
  headers.set("X-NIRF-Cache", "MISS");
  let timing = `d1;dur=${Math.round(performance.now() - started)}`;
  if (env.DATASET_RELEASE) headers.set("X-NIRF-Release", env.DATASET_RELEASE);
  headers.set("Cache-Control", status === 404 ? "no-store" : /^\/data\/rank\/.*\.[a-f0-9]{12}\./.test(path)
    ? "public, max-age=31536000, immutable" : "public, max-age=60, s-maxage=3600");
  const empty = new Response(null, { status, headers });
  const conditional = cachedResponse(request, empty);
  if (conditional !== empty) return conditional;
  const cacheable = env.DATASET_RELEASE && status === 200 && resource.parts <= CACHE_PART_LIMIT;

  let body = bodyStream(db, path, resource.parts, initial);
  if (resource.encoding) body = body.pipeThrough(new DecompressionStream("gzip"));
  if (resource.encoding === "template") {
    const renderStarted = performance.now();
    const rendered = await env.RENDERER.fetch("https://renderer.internal/", {
      method: "POST", headers: { "X-NIRF-Path": path }, body,
    });
    if (!rendered.ok) return new Response("Could not render this page", { status: 502 });
    timing += `, render;dur=${Math.round(performance.now() - renderStarted)}`;
    body = rendered.body;
  }
  headers.set("Server-Timing", timing);
  const response = new Response(body, { status, headers });
  if (cacheable) waitUntil(caches.default.put(cacheKey, response.clone()).catch(console.error));
  return response;
}
