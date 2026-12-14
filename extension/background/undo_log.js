/* 执行撤销日志：持久化变更前状态，并按最近一次 execution 逆序回滚。 */

(function attachUndoLog(globalScope) {
  const root = globalScope.BookmarkAdvisor || (globalScope.BookmarkAdvisor = {});
  const background = root.Background || (root.Background = {});

  if (!root.Protocol && typeof require === "function") {
    require("../shared/message_protocol.js");
  }
  const protocol = root.Protocol;
  if (!protocol) {
    throw new Error("shared/message_protocol.js must load before background/undo_log.js");
  }

  const TYPES = Object.freeze({
    MOVE: "move",
    RENAME: "rename",
    DELETE_FOLDER: "delete_folder",
    CREATE_FOLDER: "create_folder",
    REORDER_FOLDER: "reorder_folder",
  });
  const MAX_EXECUTION_IDS = 20;
  const TAIL_SIZE = 128;

  function create(dependencies) {
    const options = dependencies || {};
    const storage = options.storage;
    const bookmarkApi = options.bookmarkApi;
    const bookmarkTree = options.bookmarkTree;

    if (!storage || typeof storage.get !== "function" || typeof storage.set !== "function") {
      throw new Error("UndoLog requires a storage adapter with get/set methods.");
    }
    if (!bookmarkApi) {
      throw new Error("UndoLog requires a bookmark api adapter.");
    }
    if (!bookmarkTree || typeof bookmarkTree.ensureFolderPath !== "function") {
      throw new Error("UndoLog requires bookmarkTree.ensureFolderPath(path).");
    }

    const storageKey = protocol.STORAGE_KEYS.UNDO_LOG;
    const archiveKey = protocol.STORAGE_KEYS.UNDO_ARCHIVE;
    // Execution is serialized by the mutation lock. Cache the current tail
    // only after a successful write, and reload on execution ID changes.
    let tail = null;

    async function readLog() {
      const [archive, latest] = await Promise.all([storage.get(archiveKey), storage.get(storageKey)]);
      return (archive || []).concat(latest || []);
    }

    async function writeLog(log) {
      // Existing one-key logs are readable without migration. Rotate both
      // keys in the same storage operation, never between bookmark writes.
      if (!storage.setMany) {
        await storage.set(storageKey, log);
        tail = null;
        return;
      }
      const split = log.length > TAIL_SIZE ? log.length - 1 : 0;
      const latest = log.slice(split);
      await storage.setMany({ [archiveKey]: log.slice(0, split), [storageKey]: latest });
      tail = latest;
    }

    async function recordUndo(executionId, action, before, undoType) {
      const entry = {
        undo_id: `undo-${Date.now()}-${Math.random().toString(16).slice(2)}`,
        execution_id: executionId,
        action_id: action.action_id || "",
        action_type: action.action_type,
        before,
        undo_action: undoType === TYPES.DELETE_FOLDER
          ? { type: TYPES.DELETE_FOLDER, id: before.id }
          : undoType === TYPES.RENAME
            ? { type: TYPES.RENAME, id: before.id, title: before.title }
            : undoType === TYPES.CREATE_FOLDER
              ? { type: TYPES.CREATE_FOLDER, path: before.path }
              : undoType === TYPES.REORDER_FOLDER
                ? { type: TYPES.REORDER_FOLDER, id: before.id, childIds: Array.isArray(before.childIds) ? before.childIds.slice() : [] }
                : { type: TYPES.MOVE, id: before.id, parentId: before.parentId },
        timestamp: new Date().toISOString(),
      };

      if (tail?.length && tail.length < TAIL_SIZE && tail[tail.length - 1].execution_id === executionId) {
        const next = tail.concat(entry);
        await storage.set(storageKey, next);
        tail = next;
      } else {
        const log = await readLog();
        log.push(entry);
        const ids = [...new Set(log.map((item) => item.execution_id))];
        const keep = new Set(ids.slice(-MAX_EXECUTION_IDS));
        await writeLog(ids.length > MAX_EXECUTION_IDS ? log.filter(item => keep.has(item.execution_id)) : log);
      }
      return entry.undo_id;
    }

    // Undo entries are written before mutation. Mark only moves confirmed by
    // the browser, in one write per execution. Undo and expiry remove both.
    async function confirmClassifications(moves) {
      const log = await readLog();
      for (const entry of log) {
        const move = moves.get(entry.undo_id);
        if (move && entry.action_type === "move_bookmark") {
          entry.classification = move;
        }
      }
      await writeLog(log);
    }

    async function recentClassifications(snapshot) {
      const log = await readLog();
      if (!Array.isArray(log) || !log.length) return [];
      const current = new Map(snapshot.bookmarks.map((bookmark) => [bookmark.id, bookmark]));
      const edits = [];
      const applied = [];
      for (let i = log.length - 1; i >= 0; i--) {
        const entry = log[i];
        const before = entry?.before;
        if (!before || !current.has(before.id)) continue;
        const bookmark = current.get(before.id);
        // Never fall back to a stale decision for the same bookmark.
        current.delete(before.id);
        const move = entry.classification;
        if (entry.action_type !== "move_bookmark" || !move?.folderId ||
            move.folderId !== bookmark.folder_id || before.url !== bookmark.url) continue;
        const edited = move.edited === true;
        (edited ? edits : applied).push({ id: bookmark.id, edited });
      }
      return edits.concat(applied);
    }

    function recordMovedNode(executionId, action, before) {
      return recordUndo(executionId, action, before, TYPES.MOVE);
    }

    function recordRenamedFolder(executionId, action, before) {
      return recordUndo(executionId, action, before, TYPES.RENAME);
    }

    function recordCreatedFolder(executionId, action, before) {
      return recordUndo(executionId, action, before, TYPES.DELETE_FOLDER);
    }

    function recordDeletedFolder(executionId, action, before) {
      return recordUndo(executionId, action, before, TYPES.CREATE_FOLDER);
    }

    function recordReorderedFolder(executionId, action, before) {
      return recordUndo(executionId, action, before, TYPES.REORDER_FOLDER);
    }

    async function undoLastExecution() {
      tail = null;
      const log = await readLog();
      if (log.length === 0) {
        return { undone: false, reason: "No undo log entries found." };
      }

      const lastExecutionId = log[log.length - 1].execution_id;
      const entries = [];
      const remaining = [];
      for (const entry of log) {
        (entry.execution_id === lastExecutionId ? entries : remaining).push(entry);
      }

      const undone = [];
      const undoFailures = [];
      for (const entry of entries.slice().reverse()) {
        try {
          const undoAction = entry.undo_action;
          if (undoAction.type === TYPES.MOVE) {
            await bookmarkApi.move(undoAction.id, { parentId: undoAction.parentId });
          } else if (undoAction.type === TYPES.RENAME) {
            await bookmarkApi.update(undoAction.id, { title: undoAction.title });
          } else if (undoAction.type === TYPES.DELETE_FOLDER) {
            await bookmarkApi.remove(undoAction.id);
          } else if (undoAction.type === TYPES.CREATE_FOLDER) {
            await bookmarkTree.ensureFolderPath(undoAction.path);
          } else if (undoAction.type === TYPES.REORDER_FOLDER) {
            const childIds = Array.isArray(undoAction.childIds) ? undoAction.childIds : [];
            for (let index = 0; index < childIds.length; index += 1) {
              try {
                await bookmarkApi.move(childIds[index], { parentId: undoAction.id, index });
              } catch (_missingChildError) {
                // Child may have been removed or moved by a subsequent undo step.
              }
            }
          }
          undone.push(entry.undo_id);
        } catch (error) {
          undoFailures.push({
            undo_id: entry.undo_id,
            error: error.message || String(error),
          });
        }
      }

      await writeLog(remaining);
      return {
        undone: true,
        execution_id: lastExecutionId,
        count: undone.length,
        failures: undoFailures,
        hasMore: remaining.length > 0,
      };
    }

    return Object.freeze({
      TYPES,
      confirmClassifications,
      recentClassifications,
      recordCreatedFolder,
      recordDeletedFolder,
      recordMovedNode,
      recordRenamedFolder,
      recordReorderedFolder,
      recordUndo,
      undoLastExecution,
    });
  }

  background.UndoLog = Object.freeze({ create, TYPES });
})(globalThis);
