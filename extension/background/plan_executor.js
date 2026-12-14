/* Reviewed plan 的执行顺序、checkpoint 与报告聚合。 */

(function attachPlanExecutor(globalScope) {
  const root = globalScope.BookmarkAdvisor || (globalScope.BookmarkAdvisor = {});
  const background = root.Background || (root.Background = {});

  function create(dependencies) {
    const options = dependencies || {};
    const planSchema = options.planSchema || root.PlanSchema;
    const executionPolicy = options.executionPolicy || background.ExecutionPolicy;
    const actionHandlers = options.actionHandlers;
    const bookmarkApi = options.bookmarkApi || background.BookmarkApi;
    const bookmarkTree = options.bookmarkTree;
    const checkpointStore = options.checkpointStore;
    const saveReport = options.saveReport;
    const now = typeof options.now === "function" ? options.now : () => new Date();
    const createExecutionId = typeof options.createExecutionId === "function"
      ? options.createExecutionId
      : () => `exec-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const locatorLabel = typeof options.locatorLabel === "function"
      ? options.locatorLabel
      : defaultLocatorLabel;

    if (!planSchema || !executionPolicy || !actionHandlers || !bookmarkApi || !bookmarkTree) {
      throw new Error("PlanExecutor requires schema, policy, handlers, bookmark api, and bookmark tree.");
    }
    if (!checkpointStore || typeof checkpointStore.save !== "function" ||
        typeof checkpointStore.clear !== "function") {
      throw new Error("PlanExecutor requires checkpointStore.save/clear.");
    }
    if (typeof saveReport !== "function") {
      throw new Error("PlanExecutor requires saveReport(report).");
    }

    async function execute(plan, executionOptions) {
      const runtime = executionOptions || {};
      const focusPath = runtime.focusPath || "";
      const sortOrder = runtime.sortOrder || "none";
      const onProgress = typeof runtime.onProgress === "function"
        ? runtime.onProgress
        : async function () {};
      const shouldCancel = typeof runtime.shouldCancel === "function"
        ? runtime.shouldCancel
        : async function () { return false; };

      executionPolicy.validateExecutablePlan(plan);
      const stopOnFailure =
        (plan.summary && plan.summary.stop_on_failure === true) ||
        (plan.details && plan.details.stop_on_failure === true);
      const executionId = createExecutionId();
      const grouped = new Map(planSchema.EXECUTION_ORDER.map((type) => [type, []]));
      for (const action of plan.actions) {
        if (executionPolicy.isExecutablePlanAction(plan, action)) {
          grouped.get(action.action_type).push(action);
        }
      }

      const succeeded = [];
      const failures = [];
      const classifications = new Map();
      const touchedFolderIds = new Set();
      const totalActions = planSchema.EXECUTION_ORDER.reduce(
        (sum, actionType) => sum + grouped.get(actionType).length,
        0,
      );
      await checkpointStore.save({
        executionId,
        totalActions,
        done: 0,
        succeeded: [],
        failures: [],
      });
      await assertNotCancelled(shouldCancel);
      await onProgress("Starting plan execution...");
      const wantsSort = sortOrder === "alpha-asc" || sortOrder === "alpha-desc";
      const needsTree = planSchema.MUTATION_ACTION_TYPES.some((type) => grouped.get(type).length) ||
        (wantsSort && Boolean(focusPath));
      const indexes = needsTree
        ? bookmarkTree.buildFolderPathIndex((await bookmarkApi.getTree())[0])
        : {};

      let stoppedOnFailure = false;
      for (const actionType of planSchema.EXECUTION_ORDER) {
        for (const action of grouped.get(actionType)) {
          await assertNotCancelled(shouldCancel);
          try {
            const outcome = await actionHandlers.apply(action, {
              executionId,
              focusPath,
              idToPath: indexes.idToPath,
              pathToId: indexes.pathToId,
            });
            if (actionType === "move_bookmark" && outcome?.undoId) {
              classifications.set(outcome.undoId, { folderId: outcome.folderId, edited: outcome.edited });
            }
            if (outcome?.folderId && !outcome.unchanged) {
              touchedFolderIds.add(outcome.folderId);
            }
            succeeded.push({
              actionId: action.action_id || "",
              actionType,
              target: action.to_path || action.target_path || locatorLabel(action),
              result: "succeeded",
              ...(outcome?.unchanged ? { unchanged: true } : {}),
              executed_at: now().toISOString(),
            });
          } catch (error) {
            failures.push({
              actionId: action.action_id || "",
              actionType,
              target: action.to_path || action.target_path || locatorLabel(action),
              error: error.message || String(error),
              executed_at: now().toISOString(),
            });
            if (stopOnFailure) {
              stoppedOnFailure = true;
              break;
            }
          }

          const done = succeeded.length + failures.length;
          await checkpointStore.save({ executionId, totalActions, done, succeeded, failures });
          await onProgress(`Executing action ${done}/${totalActions}...`);
        }
        if (stoppedOnFailure) break;
      }
      // 两个动作之间只需在下一动作之前检查一次。最后一次进度更新后也可能取消。
      if (totalActions && !stoppedOnFailure) await assertNotCancelled(shouldCancel);

      let sortedFolders = 0;
      if (!stoppedOnFailure && wantsSort && typeof bookmarkApi.getChildren === "function") {
        if (touchedFolderIds.size === 0 && focusPath && indexes.pathToId?.get(focusPath)) {
          touchedFolderIds.add(indexes.pathToId.get(focusPath));
        }
        if (touchedFolderIds.size > 0) {
          await onProgress(`Sorting ${touchedFolderIds.size} folder(s)...`);
          sortedFolders = await sortFolders(
            touchedFolderIds,
            sortOrder,
            executionId,
            shouldCancel,
          );
        }
      }

      const report = {
        plan_version: plan.plan_version || "2",
        plan_kind: plan.plan_kind || "reviewed",
        executed_at: succeeded[0]?.executed_at || now().toISOString(),
        succeeded,
        failures,
        ...(sortedFolders > 0 ? { sorted_folders: sortedFolders } : {}),
      };
      await saveReport(report);
      await checkpointStore.clear();
      if (classifications.size && options.confirmClassifications) {
        try {
          await options.confirmClassifications(classifications);
        } catch (_error) {
          // A missing hint must never turn a successful execution into a retry.
          console.warn("[BookmarkAdvisor] Could not save classification history.");
        }
      }
      await onProgress("Execution report saved for popup restore.");
      return report;
    }

    async function sortFolders(folderIds, sortOrder, executionId, shouldCancel) {
      const collator = new Intl.Collator("zh-Hans-CN", { numeric: true, sensitivity: "base" });
      const direction = sortOrder === "alpha-desc" ? -1 : 1;
      let sortedCount = 0;
      for (const folderId of folderIds) {
        await assertNotCancelled(shouldCancel);
        const children = (await bookmarkApi.getChildren(folderId)) || [];
        if (children.length < 2) continue;
        const subfolders = children.filter((child) => !child.url);
        const bookmarks = children.filter((child) => Boolean(child.url));
        if (bookmarks.length < 2) continue;
        const sortedBookmarks = bookmarks.slice().sort(
          (a, b) => direction * collator.compare(a.title || "", b.title || ""),
        );
        const desired = subfolders.concat(sortedBookmarks);
        const currentIds = children.map((child) => child.id);
        const desiredIds = desired.map((child) => child.id);
        if (currentIds.every((id, index) => id === desiredIds[index])) continue;
        if (typeof options.recordReorderedFolder === "function") {
          await options.recordReorderedFolder(
            executionId,
            { action_id: "post-sort", action_type: "sort_folder" },
            { id: folderId, childIds: currentIds },
          );
        }
        for (let index = 0; index < desired.length; index += 1) {
          await bookmarkApi.move(desired[index].id, { parentId: folderId, index });
        }
        sortedCount += 1;
      }
      return sortedCount;
    }

    return Object.freeze({ execute });
  }

  async function assertNotCancelled(shouldCancel) {
    if (await shouldCancel()) {
      const error = new Error("Cancelled by user.");
      error.name = "AbortError";
      throw error;
    }
  }

  function defaultLocatorLabel(action) {
    const bookmark = action.bookmark_locator || {};
    const folder = action.folder_locator || {};
    return bookmark.title || bookmark.id || action.bookmark_id ||
      folder.path || folder.id || action.folder_id || "";
  }

  background.PlanExecutor = Object.freeze({ create });
})(globalThis);
