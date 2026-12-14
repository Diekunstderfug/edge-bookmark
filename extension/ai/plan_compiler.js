/* LLM activation 编译、校验、规则修正与 reviewed plan finalize。 */

(function attachPlanCompiler(globalScope) {
  const root = globalScope.BookmarkAdvisor || (globalScope.BookmarkAdvisor = {});
  const ai = root.AI || (root.AI = {});

  if (typeof require === "function") {
    if (!root.PlanSchema) require("../shared/plan_schema.js");
    if (!root.PathUtils) require("../shared/path_utils.js");
    if (!ai.SnapshotModel) require("./snapshot_model.js");
  }

  const FALLBACK_RULES_SOURCE = "extension-embedded-fast-rules-fallback";

  function create(dependencies) {
    const options = dependencies || {};
    const planSchema = options.planSchema || root.PlanSchema;
    const pathUtils = options.pathUtils || root.PathUtils;
    const snapshotModel = options.snapshotModel || ai.SnapshotModel;
    const performanceApi = options.performance || globalScope.performance || { now: Date.now };
    const log = createLogger(options.log);

    if (!planSchema || !Array.isArray(planSchema.AI_ACTIVATION_ACTION_TYPES) ||
        !Array.isArray(planSchema.MUTATION_ACTION_TYPES)) {
      throw new Error("PlanCompiler requires the shared plan schema.");
    }
    if (!pathUtils || typeof pathUtils.pathWithinScope !== "function") {
      throw new Error("PlanCompiler requires pathUtils.pathWithinScope().");
    }
    if (!snapshotModel || typeof snapshotModel.bookmarkLocator !== "function") {
      throw new Error("PlanCompiler requires snapshotModel.bookmarkLocator().");
    }
    if (!performanceApi || typeof performanceApi.now !== "function") {
      throw new Error("PlanCompiler performance must expose now().");
    }

    const rulesAccess = createRulesAccess(options);
    const supportedAiActions = planSchema.AI_ACTIVATION_ACTION_TYPES;
    const executableActions = new Set(planSchema.MUTATION_ACTION_TYPES);
    const pathWithinScope = pathUtils.pathWithinScope;
    const bookmarkLocator = snapshotModel.bookmarkLocator;

    function finalizeDraftPlan({ draft, snapshot, model, autoApproveThreshold, preferences }) {
      const startedAt = performanceApi.now();
      const bookmarkIndex = new Map((snapshot.bookmarks || []).map((bookmark) => [bookmark.id, bookmark]));
      const folderIndex = new Map();
      const ambiguousPaths = new Set();
      for (const folder of snapshot.folders || []) {
        if (folderIndex.has(folder.path)) ambiguousPaths.add(folder.path);
        folderIndex.set(folder.path, folder);
      }
      const decisions = new Map();

      for (const action of draft.actions || []) {
        const normalized = normalizeAction(action);
        if (!supportedAiActions.includes(normalized.action_type)) {
          continue;
        }
        addAction(decisions, normalized);
      }

      for (const action of forcedRuleActions(snapshot, folderIndex)) {
        addAction(decisions, action, true);
      }

      if (preferences?.autoDedup === "yes") {
        for (const action of localDuplicateActions(snapshot, decisions, preferences)) {
          addAction(decisions, action);
        }
      }

      normalizeCrossBatchFolders(decisions, snapshot.folders || [], ambiguousPaths);

      const actions = Array.from(decisions.values());
      const folderDepth = preferences?.folderDepth;
      const depthEnforced = folderDepth === "flat" || folderDepth === "balanced";
      const baseDepth = snapshot.focus_path ? pathDepth(snapshot.focus_path) : 1;
      const maxCreateDepth = folderDepth === "flat" ? baseDepth + 1 : baseDepth + 2;
      const enforceDensity = depthEnforced && (snapshot.bookmarks || []).length >= 6;
      const minBookmarksForNewFolder = folderDepth === "flat" ? 3 : 2;
      const incomingMoveCounts = new Map();
      if (enforceDensity) {
        for (const action of actions) {
          if (action.status === "rejected" || action.action_type !== "move_bookmark" || !action.to_path) continue;
          const segments = action.to_path.split("/").filter(Boolean);
          let prefix = "";
          for (const segment of segments) {
            prefix += "/" + segment;
            incomingMoveCounts.set(prefix, (incomingMoveCounts.get(prefix) || 0) + 1);
          }
        }
      }

      function createFolderBlockReason(action) {
        if (!depthEnforced || action.action_type !== "create_folder") return null;
        if (action.status === "rejected" || action.status === "approved" || action.status === "edited") return null;
        if (pathDepth(action.target_path) > maxCreateDepth) {
          return {
            finalizeReason: "depth-limit-exceeded",
            suffix: "[Exceeds folder depth limit.]",
          };
        }
        if (enforceDensity && (incomingMoveCounts.get(action.target_path) || 0) < minBookmarksForNewFolder) {
          return {
            finalizeReason: "sparse-new-folder",
            suffix: "[Too few bookmarks for a new subfolder.]",
          };
        }
        return null;
      }

      const newFolders = new Set(actions.filter((action) =>
        action.action_type === "create_folder" && action.status !== "rejected" &&
        !createFolderBlockReason(action) &&
        (planSchema.isExecutableAction(action) || action.confidence >= autoApproveThreshold),
      ).map((action) => action.target_path));
      const finalized = actions.map((candidate) => {
        if (candidate.status === "rejected") return candidate;
        const action = applyActionGuardrails(candidate, bookmarkIndex, preferences);
        if (!executableActions.has(action.action_type)) {
          if (planSchema.isExecutableAction(action)) return action;
          return { ...action, status: "blocked" };
        }
        if (action.action_type === "move_bookmark" && ambiguousPaths.has(action.to_path)) {
          return blockForReview(action, "Multiple folders share the destination path.");
        }
        if (action.status === "approved" || action.status === "edited") {
          return action;
        }
        const folderBlock = createFolderBlockReason(action);
        if (folderBlock) {
          const reason = action.reason.includes(folderBlock.suffix)
            ? action.reason
            : `${action.reason} ${folderBlock.suffix}`.trim();
          return {
            ...action,
            status: "blocked",
            reason,
            details: { ...action.details, finalize_reason: folderBlock.finalizeReason },
          };
        }
        if (action.action_type === "move_bookmark" && !folderIndex.has(action.to_path) &&
            !newFolders.has(action.to_path)) {
          return {
            ...action,
            status: "blocked",
            details: { ...action.details, finalize_reason: "unconfirmed-destination" },
          };
        }
        if (action.confidence >= autoApproveThreshold) {
          return {
            ...action,
            status: "approved",
            details: {
              ...action.details,
              finalize_reason: "auto-approved",
            },
          };
        }
        return {
          ...action,
          status: "blocked",
          details: {
            ...action.details,
            finalize_reason: "below-threshold",
          },
        };
      });

      const elapsed = Math.round(performanceApi.now() - startedAt);
      log(`finalizeDraftPlan: ${finalized.length} actions, ${elapsed}ms`, "log");

      const summary = {
        overview: String((draft.summary || {}).overview || "Generated in the Edge extension via HTTPS."),
        planning_mode: "extension_https_fast",
        review_method: "extension_fast_title_domain",
        total_actions: finalized.length,
        approved_actions: finalized.filter((action) => ["approved", "edited"].includes(action.status)).length,
        blocked_actions: finalized.filter((action) => action.status === "blocked" || action.status === "proposed").length,
      };
      const rulesDiagnostic = rulesAccess.getDiagnostic();
      if (rulesDiagnostic) {
        summary.rules_diagnostic = rulesDiagnostic;
      }

      return {
        plan_version: "2",
        plan_kind: "reviewed",
        source: "bookmark-advisor-extension",
        created_at: nowTimestamp(options.clock),
        source_snapshot: snapshot.source_path || "edge-bookmarks-api",
        rules_source: rulesAccess.getSource(),
        model,
        summary,
        actions: finalized,
      };
    }

    function compileActivationPlan(activationPayload, snapshot) {
      const bookmarkIndex = new Map((snapshot.bookmarks || []).map((bookmark) => [bookmark.id, bookmark]));
      const folderIndex = new Map((snapshot.folders || []).map((folder) => [folder.id, folder]));
      const activations = activationPayload.activations || [];
      const actions = activations.map((row) => compileActivation(row, bookmarkIndex, folderIndex));
      // Only verified removals can put the last remaining copy at risk.
      const removalIds = new Set(actions
        .filter((action) => action.action_type === "remove_duplicate")
        .map((action) => action.bookmark_locator.id));
      if (removalIds.size > 1) {
        actions.forEach((action, index) => {
          if (action.action_type === "remove_duplicate" &&
              removalIds.has(String(activations[index].duplicate_of_id))) {
            actions[index] = blockForReview(action, "The original bookmark is also marked for removal.");
          }
        });
      }

      const rawSummary = activationPayload.summary;
      const safeSummary = rawSummary && typeof rawSummary === "object" && !Array.isArray(rawSummary)
        ? rawSummary
        : {};
      return { summary: safeSummary, actions };
    }

    function mergeRevisionDraft(existingPlan, deltaDraft) {
      const retained = [];
      const rejected = new Set((existingPlan.actions || [])
        .filter((action) => action.status === "rejected")
        .map(revisionActionScopeKey).filter(Boolean));
      const changes = (deltaDraft.actions || []).filter((action) =>
        !rejected.has(revisionActionScopeKey(action)));
      const replacementKeys = new Set(changes.map(revisionActionScopeKey).filter(Boolean));
      for (const action of existingPlan.actions || []) {
        const normalized = normalizeAction(action);
        const key = revisionActionScopeKey(normalized);
        if (key && replacementKeys.has(key)) {
          continue;
        }
        retained.push(normalized);
      }
      return {
        summary: {
          ...(existingPlan.summary || {}),
          ...(deltaDraft.summary || {}),
        },
        actions: retained.concat(changes),
      };
    }

    function revisionActionScopeKey(action) {
      const type = String(action.action_type || "");
      if (["move_bookmark", "remove_duplicate", "keep_for_review"].includes(type)) {
        const id = action.bookmark_locator?.id || action.bookmark_id;
        if (id) return `bookmark:${id}`;
      }
      if (["move_folder", "rename_folder", "delete_empty_folder", "keep_for_review"].includes(type)) {
        const folder = action.folder_locator || {};
        const idOrPath = folder.id || action.folder_id || folder.path;
        return idOrPath ? `folder:${idOrPath}` : "";
      }
      if (type === "create_folder") {
        return action.target_path ? `create_folder:${action.target_path}` : "";
      }
      return "";
    }

    function lintActivationPayload(activationPayload, snapshot) {
      const errors = [];
      if (!activationPayload || typeof activationPayload !== "object") {
        return ["Response must be a JSON object."];
      }
      if (!Array.isArray(activationPayload.activations)) {
        errors.push("activations must be an array.");
        return errors;
      }

      const bookmarkIndex = new Map((snapshot.bookmarks || []).map((bookmark) => [bookmark.id, bookmark]));
      const folderIndex = new Map((snapshot.folders || []).map((folder) => [folder.id, folder]));
      const focusPath = String(snapshot.focus_path || "");

      activationPayload.activations.forEach((activation, index) => {
        const path = `activations[${index}]`;
        if (!activation || typeof activation !== "object") {
          errors.push(`${path} must be an object.`);
          return;
        }
        const op = String(activation.op || "");
        const nodeId = String(activation.node_id || "");
        const target = String(activation.target || "");
        if (!supportedAiActions.includes(op)) {
          errors.push(`${path}.op must be one of ${supportedAiActions.join(", ")}.`);
          return;
        }

        if (op === "keep_for_review") {
          if (nodeId && !bookmarkIndex.has(nodeId) && !folderIndex.has(nodeId)) {
            errors.push(`${path}.node_id must reference an existing bookmark or folder id.`);
          }
        } else if (op === "create_folder") {
          if (!isAbsolutePath(target)) errors.push(`${path}.target must be an absolute folder path.`);
          if (!pathWithinScope(target, focusPath)) errors.push(`${path}.target must stay within the focused folder.`);
        } else if (op === "move_bookmark") {
          const bookmark = bookmarkIndex.get(nodeId);
          if (!bookmark) errors.push(`${path}.node_id must reference an existing bookmark id.`);
          if (bookmark && !pathWithinScope(bookmark.folder_path, focusPath)) errors.push(`${path}.node_id must stay within the focused folder.`);
          if (!isAbsolutePath(target)) errors.push(`${path}.target must be an absolute folder path.`);
          if (!pathWithinScope(target, focusPath)) errors.push(`${path}.target must stay within the focused folder.`);
        } else if (op === "move_folder") {
          const folder = folderIndex.get(nodeId);
          if (!folder) errors.push(`${path}.node_id must reference an existing folder id.`);
          if (folder && !pathWithinScope(folder.path, focusPath)) errors.push(`${path}.node_id must stay within the focused folder.`);
          if (!isAbsolutePath(target)) errors.push(`${path}.target must be an absolute folder path.`);
          if (!pathWithinScope(target, focusPath)) errors.push(`${path}.target must stay within the focused folder.`);
          if (folder && (target === folder.path || target.startsWith(`${folder.path}/`))) {
            errors.push(`${path}.target must not be the same folder or its descendant.`);
          }
        } else if (op === "rename_folder") {
          const folder = folderIndex.get(nodeId);
          if (!folder) errors.push(`${path}.node_id must reference an existing folder id.`);
          if (folder && !pathWithinScope(folder.path, focusPath)) errors.push(`${path}.node_id must stay within the focused folder.`);
        } else if (op === "remove_duplicate") {
          const bookmark = bookmarkIndex.get(nodeId);
          const duplicateOf = bookmarkIndex.get(String(activation.duplicate_of_id || ""));
          if (!bookmark) errors.push(`${path}.node_id must reference an existing bookmark id.`);
          if (bookmark && !pathWithinScope(bookmark.folder_path, focusPath)) errors.push(`${path}.node_id must stay within the focused folder.`);
          if (!duplicateOf) errors.push(`${path}.duplicate_of_id must reference an existing bookmark id.`);
        } else if (op === "delete_empty_folder") {
          const folder = folderIndex.get(nodeId);
          if (!folder) errors.push(`${path}.node_id must reference an existing folder id.`);
          if (folder && !pathWithinScope(folder.path, focusPath)) errors.push(`${path}.node_id must stay within the focused folder.`);
        }
      });

      return errors;
    }

    function pruneInvalidActivationReferences(activationPayload, snapshot) {
      if (!activationPayload || !Array.isArray(activationPayload.activations)) {
        return { payload: activationPayload, dropped: 0 };
      }
      const bookmarkIds = new Set((snapshot.bookmarks || []).map((bookmark) => String(bookmark.id || "")));
      const folderIds = new Set((snapshot.folders || []).map((folder) => String(folder.id || "")));
      const kept = [];
      let dropped = 0;
      for (const activation of activationPayload.activations) {
        if (!activation || typeof activation !== "object") {
          kept.push(activation);
          continue;
        }
        if (activationHasUnknownReferences(activation, bookmarkIds, folderIds)) {
          dropped += 1;
          continue;
        }
        kept.push(activation);
      }
      return {
        payload: { ...activationPayload, activations: kept },
        dropped,
      };
    }

    function lintErrorsAreOnlyReferenceErrors(lintErrors) {
      return lintErrors.length > 0 && lintErrors.every(
        (error) => String(error || "").includes("must reference an existing"),
      );
    }

    function activationHasUnknownReferences(activation, bookmarkIds, folderIds) {
      const op = String(activation.op || "");
      const nodeId = String(activation.node_id || "");
      if (op === "move_bookmark" || op === "remove_duplicate") {
        if (!bookmarkIds.has(nodeId)) {
          return true;
        }
        if (op === "remove_duplicate" && !bookmarkIds.has(String(activation.duplicate_of_id || ""))) {
          return true;
        }
        return false;
      }
      if (op === "move_folder" || op === "rename_folder" || op === "delete_empty_folder") {
        return !folderIds.has(nodeId);
      }
      if (op === "keep_for_review") {
        return !!nodeId && !bookmarkIds.has(nodeId) && !folderIds.has(nodeId);
      }
      return false;
    }

    function compileActivation(activation, bookmarkIndex, folderIndex) {
      const op = String(activation.op || "keep_for_review");
      const reason = sanitizeForPrompt(activation.reason || "Needs review.") || "Needs review.";
      const raw = activation.confidence;
      const confidence = typeof raw === "string" && raw.trim() ? Number(raw) : raw;
      const nodeId = String(activation.node_id || "");
      const target = String(activation.target || "");

      // A review row must still replace the old action for this node on revision.
      function review(message, score = confidence) {
        const action = reviewActivation(activation, reason, score, message);
        const bookmark = bookmarkIndex.get(nodeId);
        const folder = folderIndex.get(nodeId);
        if (bookmark) {
          action.bookmark_locator = bookmarkLocator(bookmark);
          action.from_path = bookmark.folder_path;
        } else if (folder) {
          action.folder_locator = folderLocator(folder);
          action.from_path = folder.path;
        }
        return action;
      }

      if (!Number.isFinite(confidence) || confidence < 0 || confidence > 1) {
        return review("Invalid confidence. Expected a number between 0 and 1.", 0);
      }

      if (op === "move_bookmark") {
        const bookmark = bookmarkIndex.get(nodeId);
        if (!bookmark || !isAbsolutePath(target)) {
          return review("Move bookmark activation could not be resolved locally.");
        }
        return baseCompiledAction(activation, reason, confidence, {
          action_type: "move_bookmark",
          bookmark_locator: bookmarkLocator(bookmark),
          from_path: bookmark.folder_path,
          to_path: target,
        });
      }

      if (op === "move_folder") {
        const folder = folderIndex.get(nodeId);
        if (!folder || !isAbsolutePath(target) || target === folder.path || target.startsWith(`${folder.path}/`)) {
          return review("Move folder activation could not be resolved safely.");
        }
        return baseCompiledAction(activation, reason, confidence, {
          action_type: "move_folder",
          folder_locator: folderLocator(folder),
          from_path: folder.path,
          to_path: target,
        });
      }

      if (op === "rename_folder") {
        const folder = folderIndex.get(nodeId);
        const newTitle = sanitizeForPrompt(target);
        if (!folder || !newTitle) {
          return review("Rename folder activation could not be resolved locally.");
        }
        return baseCompiledAction(activation, reason, confidence, {
          action_type: "rename_folder",
          folder_locator: folderLocator(folder),
          from_path: folder.path,
          to_name: newTitle,
        });
      }

      if (op === "create_folder") {
        if (!isAbsolutePath(target)) {
          return review("Create folder activation did not include an absolute folder path.");
        }
        return baseCompiledAction(activation, reason, confidence, {
          action_type: "create_folder",
          target_path: target,
        });
      }

      if (op === "remove_duplicate") {
        const bookmark = bookmarkIndex.get(nodeId);
        const duplicateOf = bookmarkIndex.get(String(activation.duplicate_of_id || ""));
        if (!bookmark || !duplicateOf || bookmark.id === duplicateOf.id ||
            !bookmark.normalized_url || bookmark.normalized_url !== duplicateOf.normalized_url ||
            urlFragment(bookmark.url) !== urlFragment(duplicateOf.url)) {
          return review("Duplicate removal activation could not be verified locally.");
        }
        return baseCompiledAction(activation, reason, confidence, {
          action_type: "remove_duplicate",
          bookmark_locator: bookmarkLocator(bookmark),
          from_path: bookmark.folder_path,
        });
      }

      if (op === "delete_empty_folder") {
        const folder = folderIndex.get(nodeId);
        if (!folder) {
          return review("Delete empty folder activation could not be resolved locally.");
        }
        return baseCompiledAction(activation, reason, confidence, {
          action_type: "delete_empty_folder",
          folder_locator: folderLocator(folder),
          from_path: folder.path,
        });
      }

      return review("LLM marked this item for review.");
    }

    // Normalized URLs omit fragments, which can identify distinct pages in web apps.
    function urlFragment(url) {
      const index = (url || "").indexOf("#");
      return index === -1 ? "" : url.slice(index);
    }

    function baseCompiledAction(activation, reason, confidence, fields) {
      return Object.assign({
        action_id: "",
        status: "proposed",
        reason,
        confidence,
        bookmark_locator: {},
        folder_locator: {},
        from_path: "",
        to_path: "",
        target_path: "",
        to_name: "",
        details: activationDetails(activation, reason, "compiled-activation"),
      }, fields);
    }

    function reviewActivation(activation, reason, confidence, reviewReason) {
      return baseCompiledAction(activation, `${reason} [${reviewReason}]`, confidence, {
        action_type: "keep_for_review",
        details: activationDetails(activation, reviewReason, "activation-review-required"),
      });
    }

    function activationDetails(activation, summary, guardrail) {
      return {
        evidence: {
          review_status: "derived",
          review_method: "extension-activation",
          summary: sanitizeForPrompt(summary || activation.reason || ""),
          rule_override: "",
        },
        guardrail,
        rule_override: "",
      };
    }

    function folderLocator(folder) {
      return { id: folder.id, name: folder.name, path: folder.path };
    }

    function isAbsolutePath(path) {
      return typeof path === "string" && path.startsWith("/") && path.length > 1;
    }

    function pathDepth(path) {
      return String(path || "").split("/").filter(Boolean).length;
    }

    function folderCanonicalKey(path) {
      const cleaned = String(path || "").replace(/\/+$/, "");
      const lastSlash = cleaned.lastIndexOf("/");
      if (lastSlash < 0) return cleaned.toLowerCase();
      const parent = cleaned.slice(0, lastSlash);
      const name = cleaned.slice(lastSlash + 1).toLowerCase().replace(/[\s_-]+/g, "");
      return `${parent}/${name}`;
    }

    function normalizeCrossBatchFolders(decisions, folders, ambiguousPaths) {
      const existingByCanonical = new Map();
      const ambiguousCanonical = new Set();
      for (const folder of folders) {
        if (!folder.path || ambiguousPaths.has(folder.path)) continue;
        const key = folderCanonicalKey(folder.path);
        if (existingByCanonical.has(key) && existingByCanonical.get(key) !== folder.path) {
          ambiguousCanonical.add(key);
        } else {
          existingByCanonical.set(key, folder.path);
        }
      }
      for (const key of ambiguousCanonical) existingByCanonical.delete(key);

      const createdByCanonical = new Map();
      const pathRemap = new Map();
      const keysToDelete = [];

      for (const [decisionKey, action] of decisions.entries()) {
        if (action.action_type !== "create_folder" || action.status === "rejected" || !action.target_path) {
          continue;
        }
        const canonicalKey = folderCanonicalKey(action.target_path);
        if (existingByCanonical.has(canonicalKey)) {
          const existingPath = existingByCanonical.get(canonicalKey);
          if (existingPath !== action.target_path) {
            pathRemap.set(action.target_path, existingPath);
          }
          keysToDelete.push(decisionKey);
          continue;
        }
        const prev = createdByCanonical.get(canonicalKey);
        if (!prev) {
          createdByCanonical.set(canonicalKey, { decisionKey, action });
          continue;
        }
        if (action.confidence > prev.action.confidence) {
          pathRemap.set(prev.action.target_path, action.target_path);
          keysToDelete.push(prev.decisionKey);
          createdByCanonical.set(canonicalKey, { decisionKey, action });
        } else {
          pathRemap.set(action.target_path, prev.action.target_path);
          keysToDelete.push(decisionKey);
        }
      }

      for (const key of keysToDelete) {
        decisions.delete(key);
      }

      if (pathRemap.size === 0) return;

      for (const [decisionKey, action] of decisions.entries()) {
        if ((action.action_type === "move_bookmark" || action.action_type === "move_folder") &&
            action.to_path && pathRemap.has(action.to_path)) {
          decisions.set(decisionKey, { ...action, to_path: pathRemap.get(action.to_path) });
        }
      }
    }

    function localDuplicateActions(snapshot, decisions, preferences) {
      const rules = rulesAccess.getRules();
      const protectedSet = new Set(rules.protected_paths || []);
      const protectRoot = preferences?.protectRootLooseBookmarks !== "no";
      const focusPath = String(snapshot.focus_path || "");
      const groups = new Map();

      for (const bookmark of snapshot.bookmarks || []) {
        if (!bookmark || bookmark.review_status === "skipped_internal") continue;
        if (!bookmark.normalized_url) continue;
        if (!pathWithinScope(bookmark.folder_path, focusPath)) continue;
        if (String(bookmark.folder_path || "").split("/").includes("_Quarantine")) continue;
        const key = `${bookmark.normalized_url}#${urlFragment(bookmark.url)}`;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(bookmark);
      }

      const actions = [];
      for (const group of groups.values()) {
        if (group.length < 2) continue;
        const ranked = group.slice().sort((a, b) => {
          const aRoot = protectedSet.has(a.folder_path) ? 1 : 0;
          const bRoot = protectedSet.has(b.folder_path) ? 1 : 0;
          if (aRoot !== bRoot) return aRoot - bRoot;
          return pathDepth(b.folder_path) - pathDepth(a.folder_path);
        });
        const canonical = ranked[0];
        for (const copy of ranked.slice(1)) {
          if (protectRoot && protectedSet.has(copy.folder_path)) continue;
          if (decisions.has(`bookmark:${copy.id}`)) continue;
          actions.push(normalizeAction({
            action_type: "remove_duplicate",
            status: "approved",
            confidence: 0.99,
            reason: `Duplicate URL detected locally (keep: ${canonical.title || canonical.id})`,
            bookmark_locator: bookmarkLocator(copy),
            from_path: copy.folder_path,
            details: {
              evidence: {
                review_status: copy.review_status || "reviewed",
                review_method: "local-dedup",
                summary: "Duplicate normalized URL",
                rule_override: "",
              },
              guardrail: "local-dedup",
              rule_override: "",
            },
          }));
        }
      }
      return actions;
    }

    function applyActionGuardrails(action, bookmarkIndex, preferences) {
      if (!["move_bookmark", "remove_duplicate"].includes(action.action_type)) {
        return action;
      }
      const bookmark = bookmarkIndex.get(action.bookmark_locator.id);
      if (!bookmark) {
        return blockForReview(action, "Bookmark locator could not be verified in the current snapshot.");
      }
      if (bookmark.review_status === "skipped_internal") {
        return blockForReview(action, "Internal URL skipped by fast review.");
      }
      if (preferences?.protectRootLooseBookmarks !== "no" &&
          rulesAccess.getRules().protected_paths.includes(bookmark.folder_path)) {
        return blockForReview(action, "Blocked by protected root loose-bookmark rule.");
      }
      if (action.action_type === "move_bookmark" && action.to_path === bookmark.folder_path) {
        return blockForReview(action, "Bookmark is already in this folder.");
      }
      return action;
    }

    function blockForReview(action, reason) {
      return {
        ...action,
        action_type: "keep_for_review",
        status: "blocked",
        to_path: "",
        target_path: "",
        reason: `${action.reason} [${reason}]`,
        details: {
          ...action.details,
          guardrail: "extension-review-required",
        },
      };
    }

    function addAction(decisions, action, forced = false) {
      const id = action.bookmark_locator.id;
      const key = id ? `bookmark:${id}` : [
        action.action_type,
        action.folder_locator.id || action.folder_locator.path,
        action.to_path || action.target_path || action.to_name || "",
      ].join("::");
      const previous = decisions.get(key);
      if (!previous || action.status === "rejected") {
        decisions.set(key, action);
        return;
      }
      if (!id || previous.status === "rejected" || previous.status === "edited") return;
      if (previous.action_type === "keep_for_review") return;
      if (forced || action.action_type === "keep_for_review" || action.status === "edited") {
        decisions.set(key, action);
      } else if (previous.action_type !== action.action_type || previous.to_path !== action.to_path) {
        decisions.set(key, blockForReview(previous, "Conflicting decisions for the same bookmark."));
      }
    }

    function forcedRuleActions(snapshot, folderIndex) {
      const rules = rulesAccess.getRules();
      const actions = [];
      const focusPath = String(snapshot.focus_path || "");
      for (let index = 0; index < rules.folder_relocations.length; index += 1) {
        const rule = rules.folder_relocations[index];
        const folder = folderIndex.get(rule.from);
        if (!folder || !pathWithinScope(folder.path, focusPath)) {
          continue;
        }
        if (!pathWithinScope(rule.to, focusPath)) {
          continue;
        }
        actions.push(normalizeAction({
          action_type: "move_folder",
          status: "approved",
          reason: rule.reason,
          confidence: 0.99,
          folder_locator: { id: folder.id, name: folder.name, path: folder.path },
          from_path: folder.path,
          to_path: rule.to,
          details: {
            evidence: {
              review_status: "derived",
              review_method: "forced-rule",
              summary: rule.reason,
              rule_override: "forced-folder-relocation",
            },
            guardrail: "forced-folder-relocation",
            rule_override: "forced-folder-relocation",
          },
        }));
      }

      const matches = new Map();
      for (const rule of rules.bookmark_relocations) {
        if (!pathWithinScope(rule.to, focusPath)) continue;
        for (const bookmark of snapshot.bookmarks || []) {
          if (!pathWithinScope(bookmark.folder_path, focusPath) || !bookmarkMatchesRule(bookmark, rule)) {
            continue;
          }
          if (!matches.has(bookmark)) {
            matches.set(bookmark, { rule, targets: new Set() });
          }
          matches.get(bookmark).targets.add(rule.to);
        }
      }

      for (const [bookmark, { rule, targets }] of matches) {
        const conflict = targets.size > 1;
        const reason = conflict
          ? `Conflicting bookmark rules: ${Array.from(targets).join(" / ")}`
          : rule.reason;
        const guardrail = conflict ? "conflicting-bookmark-rules" : "forced-bookmark-relocation";
        actions.push(normalizeAction({
          action_type: conflict ? "keep_for_review" : "move_bookmark",
          status: conflict ? "blocked" : "approved",
          reason,
          confidence: conflict ? 0 : 0.98,
          bookmark_locator: bookmarkLocator(bookmark),
          from_path: bookmark.folder_path,
          to_path: conflict ? "" : rule.to,
          details: {
            evidence: {
              review_status: bookmark.review_status || "reviewed",
              review_method: "forced-rule",
              summary: reason,
              rule_override: guardrail,
            },
            guardrail,
            rule_override: guardrail,
          },
        }));
      }
      return actions;
    }

    function bookmarkMatchesRule(bookmark, rule) {
      const match = rule.match || {};
      if (match.folder_path && bookmark.folder_path !== match.folder_path) {
        return false;
      }
      if (match.title_contains && !bookmark.title.toLowerCase().includes(match.title_contains.toLowerCase())) {
        return false;
      }
      if (match.title_equals && bookmark.title !== match.title_equals) {
        return false;
      }
      if (match.url_contains) {
        const needle = match.url_contains.toLowerCase();
        if (!bookmark.url.toLowerCase().includes(needle)) return false;
        // 自动移动只采信站点和路径，忽略搜索词、重定向参数和片段。
        try {
          const url = new URL(bookmark.url);
          if (/^(?:[a-z0-9-]+\.)+[a-z]{2,}$/.test(needle)) {
            const host = url.hostname.replace(/\.$/, "");
            return host === needle || host.endsWith(`.${needle}`);
          }
          return (url.origin + url.pathname).toLowerCase().includes(needle);
        } catch (_error) {
          return false;
        }
      }
      return true;
    }

    function normalizeAction(action) {
      const bookmark = action.bookmark_locator || {};
      const folder = action.folder_locator || {};
      const details = action.details || {};
      const evidence = details.evidence || {};
      return {
        action_id: String(action.action_id || ""),
        action_type: String(action.action_type || ""),
        status: String(action.status || "proposed"),
        reason: String(action.reason || ""),
        confidence: finiteNumber(action.confidence, 0),
        bookmark_locator: {
          id: String(bookmark.id || action.bookmark_id || ""),
          title: String(bookmark.title || ""),
          url: String(bookmark.url || ""),
          normalized_url: String(bookmark.normalized_url || ""),
          folder_path: String(bookmark.folder_path || ""),
        },
        folder_locator: {
          id: String(folder.id || action.folder_id || ""),
          name: String(folder.name || ""),
          path: String(folder.path || ""),
        },
        from_path: String(action.from_path || bookmark.folder_path || folder.path || ""),
        to_path: String(action.to_path || ""),
        target_path: String(action.target_path || ""),
        to_name: String(action.to_name || ""),
        details: {
          evidence: {
            review_status: String(evidence.review_status || "derived"),
            review_method: String(evidence.review_method || "extension-fast"),
            summary: String(evidence.summary || action.reason || ""),
            rule_override: String(evidence.rule_override || ""),
          },
          guardrail: String(details.guardrail || ""),
          rule_override: String(details.rule_override || ""),
          ...(details.review_agreed === true ? { review_agreed: true } : {}),
          ...(typeof details.rejection_reason === "string" ? { rejection_reason: details.rejection_reason } : {}),
        },
      };
    }

    return Object.freeze({
      activationDetails,
      activationHasUnknownReferences,
      addAction,
      applyActionGuardrails,
      baseCompiledAction,
      blockForReview,
      bookmarkMatchesRule,
      compileActivation,
      compileActivationPlan,
      finalizeDraftPlan,
      folderLocator,
      forcedRuleActions,
      isAbsolutePath,
      lintActivationPayload,
      lintErrorsAreOnlyReferenceErrors,
      mergeRevisionDraft,
      normalizeAction,
      pruneInvalidActivationReferences,
      reviewActivation,
      revisionActionScopeKey,
    });
  }

  function createRulesAccess(options) {
    const injected = options.fastRules || options.getFastRules;
    let getRules;
    let instance = null;
    if (injected && typeof injected === "object" && typeof injected.get === "function") {
      instance = injected;
      getRules = injected.get.bind(injected);
    } else if (typeof injected === "function") {
      getRules = function () {
        const value = injected();
        if (value && typeof value.get === "function") {
          return value.get();
        }
        return value;
      };
    } else {
      throw new Error("PlanCompiler requires getFastRules() or a fastRules instance.");
    }

    const sourceGetter = options.getRulesSource ||
      (instance && typeof instance.getSource === "function" ? instance.getSource.bind(instance) : null) ||
      (typeof injected.getSource === "function" ? injected.getSource.bind(injected) : null);
    const diagnosticGetter = options.getRulesDiagnostic ||
      (instance && typeof instance.getDiagnostic === "function" ? instance.getDiagnostic.bind(instance) : null) ||
      (typeof injected.getDiagnostic === "function" ? injected.getDiagnostic.bind(injected) : null);

    return {
      getRules,
      getSource: sourceGetter || function () { return FALLBACK_RULES_SOURCE; },
      getDiagnostic: diagnosticGetter || function () { return ""; },
    };
  }

  function sanitizeForPrompt(text) {
    if (!text) return "";
    const cleaned = String(text)
      .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, "")
      .replace(/[\r\n\t]/g, " ")
      .replace(/ {2,}/g, " ")
      .trim();
    return cleaned.length > 500 ? cleaned.slice(0, 500) : cleaned;
  }

  function finiteNumber(value, fallback) {
    const numberValue = Number(value);
    return Number.isFinite(numberValue) ? numberValue : fallback;
  }

  function nowTimestamp(clock) {
    if (typeof clock === "function") {
      return new Date(Number(clock())).toISOString();
    }
    if (clock && typeof clock.now === "function") {
      return new Date(Number(clock.now())).toISOString();
    }
    return new Date().toISOString();
  }

  function createLogger(logger) {
    if (typeof logger === "function") {
      return function log(message, level) {
        try {
          const result = logger(message, level);
          if (result && typeof result.catch === "function") result.catch(function () {});
        } catch (_error) {
          // 诊断日志不得改变编译结果。
        }
      };
    }
    return function log(message, level) {
      const consoleApi = globalScope.console;
      if (!consoleApi) return;
      const method = level === "error" ? "error" : level === "warn" ? "warn" : "log";
      if (typeof consoleApi[method] === "function") {
        consoleApi[method]("[BookmarkAdvisor]", message);
      }
    };
  }

  ai.PlanCompiler = Object.freeze({ create });
})(globalThis);
