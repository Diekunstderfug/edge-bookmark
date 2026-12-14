/* AI 规划快照分批、并发映射与 activation 合并。 */

(function attachAiBatching(globalScope) {
  const root = globalScope.BookmarkAdvisor || (globalScope.BookmarkAdvisor = {});
  const ai = root.AI || (root.AI = {});
  const PART_SIZE = 50;
  const CONCURRENCY = 3;

  function splitPlanningSnapshot(snapshot, threshold, size) {
    const bookmarks = snapshot.bookmarks || [];
    if (bookmarks.length <= threshold) {
      return [snapshot];
    }
    const parts = [];
    for (let index = 0; index < bookmarks.length; index += size) {
      parts.push({
        ...snapshot,
        bookmarks: bookmarks.slice(index, index + size),
      });
    }
    return parts;
  }

  async function mapWithConcurrency(items, concurrency, mapper) {
    const results = new Array(items.length);
    let nextIndex = 0;
    const workers = new Array(Math.min(concurrency, items.length)).fill(null).map(async () => {
      while (nextIndex < items.length) {
        const index = nextIndex;
        nextIndex += 1;
        try {
          results[index] = await mapper(items[index], index);
        } catch (error) {
          nextIndex = items.length;
          throw error;
        }
      }
    });
    await Promise.all(workers);
    return results;
  }

  function mergeActivationPayloads(payloads) {
    const summaryParts = [];
    const activationByKey = new Map();
    // Keep competing destinations for the compiler to flag for review.

    for (const payload of payloads || []) {
      const overview = payload && payload.summary ? payload.summary.overview : "";
      if (overview) {
        summaryParts.push(String(overview));
      }
      for (const activation of (payload && payload.activations) || []) {
        const key = activationDedupeKey(activation);
        const existing = activationByKey.get(key);
        if (existing && !activationShouldReplace(existing, activation)) {
          continue;
        }
        activationByKey.set(key, activation);
      }
    }

    return {
      summary: {
        overview: summaryParts.length ? summaryParts.join("; ") : "Generated in cached parts.",
      },
      activations: Array.from(activationByKey.values()),
    };
  }

  function activationDedupeKey(activation) {
    return [
      String(activation.op || ""),
      String(activation.node_id || ""),
      String(activation.target || ""),
      String(activation.duplicate_of_id || ""),
    ].join("::");
  }

  function activationShouldReplace(existing, candidate) {
    const existingConfidence = finiteNumber(existing.confidence, 0);
    const candidateConfidence = finiteNumber(candidate.confidence, 0);
    return candidateConfidence > existingConfidence;
  }

  function finiteNumber(value, fallback) {
    const numberValue = Number(value);
    return Number.isFinite(numberValue) ? numberValue : fallback;
  }

  ai.Batching = Object.freeze({
    PART_SIZE,
    CONCURRENCY,
    activationDedupeKey,
    activationShouldReplace,
    mapWithConcurrency,
    mergeActivationPayloads,
    splitPlanningSnapshot,
  });
})(globalThis);
