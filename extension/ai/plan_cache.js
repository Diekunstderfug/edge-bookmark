/* Short-lived model responses. The service worker owns storage, including in offscreen mode. */
(function attachPlanCache(globalScope) {
  const root = globalScope.BookmarkAdvisor || (globalScope.BookmarkAdvisor = {});
  const ai = root.AI || (root.AI = {});
  const TTL_MS = 15 * 60 * 1000;
  const MAX_PARTS = 64;
  const MAX_CHARS = 512 * 1024;
  const MAX_PART_CHARS = 48 * 1024;

  // A title may be shortened in the prompt, and the URL is intentionally
  // omitted. Check the underlying bookmark identity as well as the exact prompt.
  async function keyFor(request, schema) {
    const input = JSON.stringify([
      "generation-v1", request.apiBaseUrl, request.apiStyle, request.model, request.apiKey,
      request.systemText, request.userText, schema,
      request.snapshot.bookmarks.map(b => [b.id, b.title, b.url, b.normalized_url, b.folder_id, b.folder_path]),
      request.snapshot.folders.map(f => [f.id, f.path]),
    ]);
    const digest = await globalScope.crypto.subtle.digest("SHA-256", new TextEncoder().encode(input));
    return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
  }

  // Never store the prompt, credentials, snapshot, reviewed actions or extra provider fields.
  function compact(payload) {
    if (!Array.isArray(payload?.activations) || payload.activations.length > 80) return null;
    const activations = [];
    for (const row of payload.activations) {
      if (!row || typeof row.op !== "string" || typeof row.node_id !== "string" ||
          !Number.isFinite(row.confidence) || row.confidence < 0 || row.confidence > 1 ||
          typeof row.reason !== "string" ||
          (row.target != null && typeof row.target !== "string") ||
          (row.duplicate_of_id != null && typeof row.duplicate_of_id !== "string")) return null;
      const { op, node_id, target, duplicate_of_id, confidence, reason } = row;
      activations.push({ op, node_id, target, duplicate_of_id, confidence, reason });
    }
    return { summary: { overview: String(payload.summary?.overview || "") }, activations };
  }

  function create({ now = Date.now } = {}) {
    const entries = new Map();
    let size = 0;
    let dirty = false;

    function discard(key) {
      const old = entries.get(key);
      if (!old) return;
      size -= old.length;
      entries.delete(key);
      dirty = true;
    }

    function get(key) {
      const entry = entries.get(key);
      if (!entry) return null;
      if (entry.expires <= now()) {
        discard(key);
        return null;
      }
      entries.delete(key);
      entries.set(key, entry);
      return entry.payload;
    }

    function put(key, value, expires = now() + TTL_MS) {
      if (!/^[a-f0-9]{64}$/.test(key) || !Number.isFinite(expires) || expires <= now()) return;
      const payload = compact(value);
      if (!payload) return;
      const length = JSON.stringify(payload).length;
      if (length > MAX_PART_CHARS) return;
      discard(key);
      entries.set(key, { payload, expires, length });
      size += length;
      dirty = true;
      while (entries.size > MAX_PARTS || size > MAX_CHARS) {
        discard(entries.keys().next().value);
      }
    }

    function restore(records) {
      if (!Array.isArray(records)) return;
      for (const record of records.slice(-MAX_PARTS)) {
        if (record && Number.isFinite(record.expires)) put(record.key, record.payload, record.expires);
      }
      dirty = entries.size !== records.length;
    }

    function changes() {
      if (!dirty) return null;
      dirty = false;
      return Array.from(entries, ([key, { payload, expires }]) => ({ key, payload, expires }));
    }

    return Object.freeze({ get, put, restore, changes });
  }

  ai.PlanCache = Object.freeze({ create, keyFor });
})(globalThis);
