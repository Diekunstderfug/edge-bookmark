/* OpenAI-compatible 书签计划 facade：配置归一化、请求编排与模块组装。 */

(function attachBookmarkAdvisorAI(globalScope) {
  if (typeof require === "function") {
    const root = globalScope.BookmarkAdvisor || {};
    if (!root.PlanSchema) require("./shared/plan_schema.js");
    if (!root.AIEndpoint) require("./shared/ai_endpoint.js");
    if (!root.PathUtils) require("./shared/path_utils.js");
    const ai = (globalScope.BookmarkAdvisor && globalScope.BookmarkAdvisor.AI) || {};
    if (!ai.FastRules) require("./ai/fast_rules.js");
    if (!ai.SnapshotModel) require("./ai/snapshot_model.js");
    if (!ai.Batching) require("./ai/batching.js");
    if (!ai.PlanCache) require("./ai/plan_cache.js");
    if (!ai.PromptCodec) require("./ai/prompt_codec.js");
    if (!ai.ResponseCodec) require("./ai/response_codec.js");
    if (!ai.ProviderClient) require("./ai/provider_client.js");
    if (!ai.PlanCompiler) require("./ai/plan_compiler.js");
  }

  const shared = globalScope.BookmarkAdvisor || {};
  const planSchema = shared.PlanSchema;
  const aiEndpoint = shared.AIEndpoint;
  const pathUtils = shared.PathUtils;
  const aiModules = shared.AI || {};
  if (!planSchema || !aiEndpoint || !pathUtils ||
      !aiModules.FastRules || !aiModules.SnapshotModel || !aiModules.Batching ||
      !aiModules.PromptCodec || !aiModules.ResponseCodec || !aiModules.ProviderClient ||
      !aiModules.PlanCompiler || !aiModules.PlanCache) {
    throw new Error("Shared and AI foundation modules must load before ai_planner.js");
  }

  const DEFAULT_API_BASE_URL = aiEndpoint.DEFAULT_API_BASE_URL;
  const DEFAULT_MODEL = "gpt-5.4-mini";
  const DEFAULT_API_STYLE = aiEndpoint.DEFAULT_API_STYLE;
  const DEFAULT_MAX_ACTIONS = 40;
  const MAX_ACTIONS_LIMIT = 80;
  const DEFAULT_APPROVE_THRESHOLD = 0.85;
  const DEFAULT_MAX_RETRIES = 1;
  const localCache = aiModules.PlanCache.create();

  const dynamicChrome = {};
  Object.defineProperty(dynamicChrome, "runtime", {
    get: function () {
      return globalScope.chrome && globalScope.chrome.runtime;
    },
  });
  const fastRules = aiModules.FastRules.create({
    chrome: dynamicChrome,
    fetch: function (...args) { return globalScope.fetch(...args); },
    log: debugLog,
  });
  const snapshotModel = aiModules.SnapshotModel;
  const batching = aiModules.Batching;
  const promptCodec = aiModules.PromptCodec.create({
    getFastRules: () => fastRules.get(),
    supportedActions: planSchema.AI_ACTIVATION_ACTION_TYPES,
    finiteNumber,
  });
  const responseCodec = aiModules.ResponseCodec;
  const providerClient = aiModules.ProviderClient.create({
    aiEndpoint,
    fetch: function (...args) { return globalScope.fetch(...args); },
    log: function (level, error) {
      debugLog(error && error.message ? error.message : String(error), level);
    },
  });
  const planCompiler = aiModules.PlanCompiler.create({
    planSchema,
    pathUtils,
    snapshotModel,
    fastRules,
    log: debugLog,
  });

  async function generateReviewedPlan(options) {
    if (options.signal && options.signal.aborted) {
      throw createAbortError("The operation was aborted.");
    }
    await fastRules.load();
    const apiKey = String(options.apiKey || "").trim();
    if (!apiKey) {
      throw new Error("OpenAI API key is required for HTTPS planning.");
    }

    const snapshot = options.snapshot || {};
    const apiBaseUrl = normalizeApiBaseUrl(
      options.apiBaseUrl || options.baseUrl || DEFAULT_API_BASE_URL,
    );
    const apiStyle = normalizeApiStyle(options.apiStyle || DEFAULT_API_STYLE);
    const model = String(options.model || DEFAULT_MODEL).trim() || DEFAULT_MODEL;
    const maxActions = boundedMaxActions(options.maxActions);
    const autoApproveThreshold = finiteNumber(
      options.autoApproveThreshold,
      DEFAULT_APPROVE_THRESHOLD,
    );
    const requestTimeoutMs = requestTimeoutMsWithinMv3Lifetime(options.requestTimeoutMs);
    const maxRetries = options.maxRetries;
    const focusPath = String(options.focusPath || "").trim();
    const userInstruction = String(options.userInstruction || "").trim();
    const onProgress = typeof options.onProgress === "function"
      ? options.onProgress
      : function () {};
    const planningSnapshot = buildPlanningSnapshot(options, snapshot, focusPath);
    const requestState = { cacheHits: 0, parts: 0 };
    const activationPayload = await requestDraftPlanMaybeBatched({
      requestState,
      planCache: options.planCache || localCache,
      refreshCache: options.refreshCache === true,
      apiKey,
      apiBaseUrl,
      apiStyle,
      model,
      maxActions,
      requestTimeoutMs,
      maxRetries,
      snapshot: planningSnapshot,
      focusPath,
      userInstruction,
      preferences: options.preferences || {},
      onProgress,
      signal: options.signal,
    });
    // eslint-disable-next-line no-console
    console.log(
      `[BookmarkAdvisor][offscreen] requestDraftPlan returned, activations=` +
      `${(activationPayload.activations || []).length}`,
    );

    await onProgress("Compiling activations...");
    let draft;
    try {
      const startedAt = performance.now();
      draft = planCompiler.compileActivationPlan(activationPayload, planningSnapshot);
      debugLog(
        `compileActivationPlan done, actions=${draft.actions.length}, ` +
        `${Math.round(performance.now() - startedAt)}ms`,
        "log",
      );
    } catch (error) {
      debugLog(`compileActivationPlan FAILED: ${error}`, "error");
      throw error;
    }

    await onProgress(`Finalizing plan (${draft.actions.length} actions)...`);
    let reviewedPlan;
    try {
      const startedAt = performance.now();
      reviewedPlan = planCompiler.finalizeDraftPlan({
        draft,
        snapshot: planningSnapshot,
        model,
        autoApproveThreshold,
        preferences: options.preferences,
      });
      debugLog(
        `finalizeDraftPlan done, ${Math.round(performance.now() - startedAt)}ms`,
        "log",
      );
    } catch (error) {
      debugLog(`finalizeDraftPlan FAILED: ${error}`, "error");
      throw error;
    }

    reviewedPlan.summary.cache_hits = requestState.cacheHits;
    reviewedPlan.summary.planning_parts = requestState.parts;
    await onProgress("Plan ready.");
    debugLog("generateReviewedPlan complete, returning result", "log");
    return {
      reviewed_plan: reviewedPlan,
      draft_summary: activationPayload.summary || {},
      planning_mode: "https_openai_compatible",
      api_style: apiStyle,
      api_base_url: apiBaseUrl,
      model,
      focus_path: focusPath,
    };
  }

  async function reviseReviewedPlan(options) {
    if (options.signal && options.signal.aborted) {
      throw createAbortError("The operation was aborted.");
    }
    await fastRules.load();
    const apiKey = String(options.apiKey || "").trim();
    if (!apiKey) {
      throw new Error("OpenAI API key is required for HTTPS planning.");
    }
    if (!options.existingPlan || !Array.isArray(options.existingPlan.actions)) {
      throw new Error("A reviewed plan is required before revision.");
    }

    const snapshot = options.snapshot || {};
    const apiBaseUrl = normalizeApiBaseUrl(
      options.apiBaseUrl || options.baseUrl || DEFAULT_API_BASE_URL,
    );
    const apiStyle = normalizeApiStyle(options.apiStyle || DEFAULT_API_STYLE);
    const model = String(options.model || DEFAULT_MODEL).trim() || DEFAULT_MODEL;
    const maxActions = boundedMaxActions(options.maxActions);
    const autoApproveThreshold = finiteNumber(
      options.autoApproveThreshold,
      DEFAULT_APPROVE_THRESHOLD,
    );
    const requestTimeoutMs = requestTimeoutMsWithinMv3Lifetime(options.requestTimeoutMs);
    const maxRetries = options.maxRetries;
    const focusPath = String(options.focusPath || "").trim();
    const userInstruction = String(options.userInstruction || "").trim();
    if (!userInstruction) {
      throw new Error("Describe how to revise the loaded plan before calling the LLM.");
    }
    const onProgress = typeof options.onProgress === "function"
      ? options.onProgress
      : function () {};
    const planningSnapshot = buildPlanningSnapshot(options, snapshot, focusPath);
    const activationPayload = await requestRevisionPlan({
      apiKey,
      apiBaseUrl,
      apiStyle,
      model,
      maxActions,
      requestTimeoutMs,
      maxRetries,
      snapshot: planningSnapshot,
      existingPlan: options.existingPlan,
      userInstruction,
      preferences: options.preferences || {},
      onProgress,
      signal: options.signal,
    });
    // eslint-disable-next-line no-console
    console.log(
      `[BookmarkAdvisor][offscreen] requestRevisionPlan returned, activations=` +
      `${(activationPayload.activations || []).length}`,
    );

    await onProgress("Compiling revision changes...");
    let draft;
    try {
      const startedAt = performance.now();
      const deltaDraft = planCompiler.compileActivationPlan(activationPayload, planningSnapshot);
      draft = planCompiler.mergeRevisionDraft(options.existingPlan, deltaDraft);
      debugLog(
        `mergeRevisionDraft done, changed=${deltaDraft.actions.length}, ` +
        `total=${draft.actions.length}, ${Math.round(performance.now() - startedAt)}ms`,
        "log",
      );
    } catch (error) {
      debugLog(`compileActivationPlan FAILED: ${error}`, "error");
      throw error;
    }

    await onProgress(`Finalizing plan (${draft.actions.length} actions)...`);
    let reviewedPlan;
    try {
      const startedAt = performance.now();
      reviewedPlan = planCompiler.finalizeDraftPlan({
        draft,
        snapshot: planningSnapshot,
        model,
        autoApproveThreshold,
        preferences: options.preferences,
      });
      debugLog(
        `finalizeDraftPlan done, ${Math.round(performance.now() - startedAt)}ms`,
        "log",
      );
    } catch (error) {
      debugLog(`finalizeDraftPlan FAILED: ${error}`, "error");
      throw error;
    }

    await onProgress("Plan ready.");
    debugLog("reviseReviewedPlan complete, returning result", "log");
    reviewedPlan.summary = {
      ...reviewedPlan.summary,
      overview: String(
        (activationPayload.summary || {}).overview ||
        "Revised in the Edge extension via HTTPS.",
      ),
      revision_instruction: userInstruction,
    };
    return {
      reviewed_plan: reviewedPlan,
      draft_summary: activationPayload.summary || {},
      planning_mode: "extension_https_revision",
      api_style: apiStyle,
      api_base_url: apiBaseUrl,
      model,
      focus_path: focusPath,
    };
  }

  function buildPlanningSnapshot(options, snapshot, focusPath) {
    const history = options.preferences?.classificationHistory === "no"
      ? [] : options.classificationHistory;
    return snapshotModel.buildPlanningSnapshot(snapshot, focusPath, history);
  }

  async function requestDraftPlanMaybeBatched(options) {
    const parts = batching.splitPlanningSnapshot(
      options.snapshot,
      batching.PART_SIZE,
      batching.PART_SIZE,
    );
    options.requestState.parts = parts.length;
    if (parts.length <= 1) {
      return requestDraftPlan(options);
    }
    await options.onProgress(
      `Large folder detected: ${options.snapshot.bookmarks.length} bookmarks, ` +
      `split into ${parts.length} cached prompt parts.`,
    );
    const controller = new AbortController();
    const abort = () => controller.abort();
    options.signal?.addEventListener("abort", abort, { once: true });
    if (options.signal?.aborted) abort();
    let payloads;
    try {
      payloads = await batching.mapWithConcurrency(parts, batching.CONCURRENCY, async (part, index) => {
        if (controller.signal.aborted) throw createAbortError();
        const partNumber = index + 1;
        await options.onProgress(
          `Planning part ${partNumber}/${parts.length} (${part.bookmarks.length} bookmarks)...`,
        );
        return requestDraftPlan({
          ...options,
          signal: controller.signal,
          maxActions: Math.min(options.maxActions, batching.PART_SIZE),
          snapshot: part,
          batchInfo: {
            partNumber,
            totalParts: parts.length,
            partBookmarkCount: part.bookmarks.length,
            actionLimit: Math.min(options.maxActions, part.bookmarks.length),
          },
        });
      });
    } finally {
      abort();
      options.signal?.removeEventListener("abort", abort);
    }
    const merged = batching.mergeActivationPayloads(payloads);
    await options.onProgress(
      `Merged ${merged.activations.length} deduplicated activations from ${parts.length} parts.`,
    );
    return merged;
  }

  async function requestDraftPlan(options) {
    const systemText = promptCodec.buildSystemPrompt(options.maxActions, options.preferences);
    const userText = promptCodec.buildUserPrompt(
      options.snapshot,
      options.focusPath,
      options.userInstruction,
      options.preferences,
      options.batchInfo,
    );
    return requestPromptPlan({
      ...options,
      systemText,
      userText,
      progressLabel: "planning",
    });
  }

  async function requestRevisionPlan(options) {
    const systemText = promptCodec.buildSystemPrompt(options.maxActions, options.preferences);
    const userText = promptCodec.buildRevisionUserPrompt(
      options.existingPlan,
      options.snapshot,
      options.userInstruction,
      options.preferences,
      options.maxActions,
    );
    return requestPromptPlan({
      ...options,
      systemText,
      userText,
      progressLabel: "plan revision",
    });
  }

  async function requestPromptPlan(options) {
    const request = { ...options, schema: promptCodec.activationResponseSchema() };
    let key;
    if (options.planCache) {
      try {
        key = await aiModules.PlanCache.keyFor(options, request.schema);
        const cached = !options.refreshCache && await options.planCache.get(key);
        if (cached && !planCompiler.lintActivationPayload(cached, options.snapshot).length) {
          if (options.signal?.aborted) throw createAbortError();
          options.requestState.cacheHits += 1;
          return cached;
        }
      } catch (error) {
        if (error.name === "AbortError") throw error;
        debugLog("Plan cache unavailable. Requesting fresh results.", "warn");
      }
    }
    if (options.signal?.aborted) throw createAbortError();
    const totalChars = options.systemText.length + options.userText.length;
    const approxTokens = Math.round(totalChars / 4);
    await options.onProgress(`Prompt size: ~${approxTokens} tokens (${totalChars} chars)`);
    const payload = await requestLintedActivationPlan(request);
    if (options.signal?.aborted) throw createAbortError();
    if (key && !request.skipCache) {
      try {
        await options.planCache.put(key, payload);
      } catch (_error) {
        debugLog("Could not cache a validated planning result.", "warn");
      }
    }
    return payload;
  }

  const MAX_BACKOFF_MS = 30000;

  async function waitForProvider(state, signal) {
    // Another batch may extend the deadline while this one is asleep.
    while (state.retryAt > Date.now()) {
      if (signal?.aborted) throw createAbortError();
      const deadline = state.retryAt;
      await new Promise((resolve, reject) => {
        const timer = setTimeout(() => {
          signal?.removeEventListener("abort", onAbort);
          resolve();
        }, deadline - Date.now());
        function onAbort() {
          clearTimeout(timer);
          reject(createAbortError());
        }
        signal?.addEventListener("abort", onAbort, { once: true });
      });
    }
  }

  // One transport retry per request. A busy service needs time to recover,
  // whereas an incompatible API format needs the next protocol in the chain.
  async function requestWithRetry(request, state) {
    for (let retry = 0; ; retry += 1) {
      await waitForProvider(state, request.signal);
      try {
        return await providerClient.requestCompatibleAttempt(request);
      } catch (error) {
        if (error.name === "AbortError" || error.compatibilityFallback) throw error;
        if (error.retryable === false) {
          throw new Error(
            `LLM request failed with non-retryable error (${error.httpStatus || "?"}): ${error.message}.`,
          );
        }
        if (error.retryAfterMs > MAX_BACKOFF_MS) {
          throw new Error(`${error.message}. Please retry after ${Math.ceil(error.retryAfterMs / 1000)}s.`);
        }
        if (retry) throw error;
        const delay = error.retryAfterMs ?? (
          (error.httpStatus === 429 ? 1000 : 400) + Math.floor(Math.random() * 200)
        );
        state.retryAt = Math.max(state.retryAt || 0, Date.now() + delay);
        await request.onProgress(
          `Temporary provider error (${error.httpStatus || "network"}). Retrying ${attemptLabel(request.attempt)} in ${delay}ms...`,
        );
      }
    }
  }

  async function requestLintedActivationPlan(options) {
    const state = options.requestState || {};
    const retries = Number.isFinite(options.maxRetries) ? options.maxRetries : DEFAULT_MAX_RETRIES;
    const maxPasses = 1 + Math.min(3, Math.max(0, Math.floor(retries)));
    const attempts = providerClient.buildRequestAttempts(options.apiStyle, options.apiBaseUrl);
    const preferred = attempts.indexOf(state.preferredAttempt);
    if (preferred > 0) attempts.unshift(...attempts.splice(preferred, 1));

    let retryFeedback = "";
    const errors = [];
    let pass = 1;
    // Advance the format only on incompatibility. Validation retries stay on
    // the working format without re-probing earlier rejected formats.
    for (let index = 0; index < attempts.length; ) {
      const attempt = attempts[index];
      await options.onProgress(
        `Calling LLM endpoint (${attemptLabel(attempt)}) for ${options.progressLabel}, ` +
        `pass ${pass}/${maxPasses}...`,
      );
      let payload;
      try {
        payload = await requestWithRetry({
          attempt,
          apiBaseUrl: options.apiBaseUrl,
          apiKey: options.apiKey,
          model: options.model,
          requestTimeoutMs: options.requestTimeoutMs,
          schema: options.schema,
          systemText: options.systemText,
          userText: options.userText + retryFeedback,
          signal: options.signal,
          onProgress: options.onProgress,
        }, state);
      } catch (error) {
        if (!error.compatibilityFallback) throw error;
        if (state.preferredAttempt === attempt) delete state.preferredAttempt;
        errors.push(`${attempt}: ${error.message}`);
        index += 1;
        continue;
      }

      let rawText;
      let activationPayload;
      try {
        rawText = responseCodec.extractAttemptText(attempt, payload);
        activationPayload = responseCodec.parseDraftPlanText(rawText);
      } catch (error) {
        if (error.name === "AbortError") throw error;
        errors.push(`${attempt}: ${error.message}`);
        if (index + 1 < attempts.length) {
          index += 1;
          continue;
        }
        if (pass >= maxPasses) break;
        retryFeedback = buildActivationRetryFeedback(["Return one complete, valid JSON object."]);
        pass += 1;
        continue;
      }

      await options.onProgress(
        `Linting ${(activationPayload.activations || []).length} activations (${rawText.length} chars)...`,
      );
      const lintErrors = planCompiler.lintActivationPayload(activationPayload, options.snapshot);
      if (lintErrors.length === 0) {
        state.preferredAttempt = attempt;
        await options.onProgress("Lint passed.");
        return activationPayload;
      }
      errors.push(`activation lint pass ${pass}: ${lintErrors.join("; ")}`);
      if (pass === maxPasses) {
        if (planCompiler.lintErrorsAreOnlyReferenceErrors(lintErrors)) {
          const pruned = planCompiler.pruneInvalidActivationReferences(activationPayload, options.snapshot);
          if (pruned.dropped > 0 && !planCompiler.lintActivationPayload(pruned.payload, options.snapshot).length) {
            await options.onProgress(
              `Dropped ${pruned.dropped} activation(s) with unknown bookmark/folder ids after retry.`,
            );
            options.skipCache = true;
            return pruned.payload;
          }
        }
        break;
      }
      retryFeedback = buildActivationRetryFeedback(lintErrors);
      await options.onProgress(`Lint failed (${lintErrors.length} issue(s)). Retrying...`);
      pass += 1;
    }

    throw new Error(`OpenAI-compatible HTTPS ${options.progressLabel} failed. ${errors.join(" | ")}`);
  }

  function buildActivationRetryFeedback(lintErrors) {
    return [
      "",
      "",
      "Your previous activation JSON failed local validation.",
      "Return corrected JSON only, using the same activation schema.",
      "Use exact node_id values copied from the B/F rows in the prompt. " +
        "Do not use URLs, titles, domains, indexes, or invented ids.",
      "Validation errors:",
      ...lintErrors.slice(0, 20).map((error) => `- ${error}`),
    ].join("\n");
  }

  function attemptLabel(attempt) {
    if (attempt === "responses_json_schema") return "Responses JSON schema";
    if (attempt === "chat_json_schema") return "Chat JSON schema";
    if (attempt === "chat_json_object") return "Chat JSON object";
    if (attempt === "completions_plain_json") return "Completions plain JSON";
    if (attempt === "anthropic_messages_json") return "Anthropic Messages JSON";
    if (attempt === "gemini_json") return "Gemini JSON";
    if (attempt === "gemini_plain_json") return "Gemini plain JSON";
    return "Chat plain JSON";
  }

  function normalizeApiBaseUrl(value) {
    return aiEndpoint.normalizeBaseUrl(value || DEFAULT_API_BASE_URL);
  }

  function endpointUrl(apiBaseUrl, endpointPath) {
    return aiEndpoint.endpointUrl(apiBaseUrl, endpointPath);
  }

  function normalizeApiStyle(value) {
    return aiEndpoint.normalizeStyle(value);
  }

  function requestTimeoutMsWithinMv3Lifetime(value) {
    return aiEndpoint.clampRequestTimeout(value, aiEndpoint.DEFAULT_REQUEST_TIMEOUT_MS);
  }

  function boundedMaxActions(value) {
    return Math.min(nonNegativeInteger(value, DEFAULT_MAX_ACTIONS), MAX_ACTIONS_LIMIT);
  }

  function nonNegativeInteger(value, fallback) {
    const numberValue = Number(value);
    if (!Number.isFinite(numberValue) || numberValue < 0) return fallback;
    return Math.floor(numberValue);
  }

  function finiteNumber(value, fallback) {
    const numberValue = Number(value);
    return Number.isFinite(numberValue) ? numberValue : fallback;
  }

  function createAbortError(message) {
    const error = new Error(message || "The operation was aborted.");
    error.name = "AbortError";
    error.code = 20;
    return error;
  }

  function debugLog(message, level) {
    const logLevel = level || "log";
    const prefix = "[BookmarkAdvisor]";
    if (logLevel === "error") {
      console.error(prefix, message);
    } else if (logLevel === "warn") {
      console.warn(prefix, message);
    } else {
      console.log(prefix, message);
    }
  }

  globalScope.BookmarkAdvisorAI = {
    generateReviewedPlan,
    reviseReviewedPlan,
    loadFastRules: () => fastRules.load(),
    _endpointUrl: endpointUrl,
    _buildRequestAttempts: providerClient.buildRequestAttempts,
    _buildRevisionUserPrompt: promptCodec.buildRevisionUserPrompt,
    _activationResponseSchema: promptCodec.activationResponseSchema,
    _compileActivationPlan: planCompiler.compileActivationPlan,
    _lintActivationPayload: planCompiler.lintActivationPayload,
    _requestTimeoutMsWithinMv3Lifetime: requestTimeoutMsWithinMv3Lifetime,
  };
})(globalThis);
