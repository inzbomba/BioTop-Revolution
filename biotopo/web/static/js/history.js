/**
 * Spec History Manager (Undo / Redo stack for BionicSpec snapshots).
 */

export function createHistoryManager({
  maxDepth = 25,
  onRestoreSpec,
  onStateChange,
} = {}) {
  const past = [];
  const future = [];
  let lastSig = null;
  let restoring = false;

  function _clone(obj) {
    return typeof structuredClone === 'function'
      ? structuredClone(obj)
      : JSON.parse(JSON.stringify(obj));
  }

  function updateButtons() {
    const btnUndo = document.getElementById('btnUndoSpec');
    const btnRedo = document.getElementById('btnRedoSpec');
    if (btnUndo) btnUndo.disabled = past.length <= 1;
    if (btnRedo) btnRedo.disabled = future.length === 0;
    if (typeof onStateChange === 'function') {
      onStateChange({ canUndo: past.length > 1, canRedo: future.length > 0 });
    }
  }

  function push(spec) {
    if (!spec || restoring) return false;
    let sig;
    try {
      sig = JSON.stringify(spec);
    } catch (_e) {
      return false;
    }
    if (sig === lastSig) return false;
    past.push({ spec: _clone(spec), sig });
    if (past.length > maxDepth) {
      past.shift();
    }
    future.length = 0;
    lastSig = sig;
    updateButtons();
    return true;
  }

  async function undo() {
    if (past.length <= 1) return false;
    const current = past.pop();
    future.push(current);
    const prev = past[past.length - 1];
    lastSig = prev.sig;
    updateButtons();
    if (typeof onRestoreSpec === 'function') {
      restoring = true;
      try {
        await onRestoreSpec(_clone(prev.spec));
      } finally {
        restoring = false;
      }
    }
    return true;
  }

  async function redo() {
    if (future.length === 0) return false;
    const next = future.pop();
    past.push(next);
    lastSig = next.sig;
    updateButtons();
    if (typeof onRestoreSpec === 'function') {
      restoring = true;
      try {
        await onRestoreSpec(_clone(next.spec));
      } finally {
        restoring = false;
      }
    }
    return true;
  }

  function clear() {
    past.length = 0;
    future.length = 0;
    lastSig = null;
    updateButtons();
  }

  function bindHotkeys() {
    if (window.__biotopHistoryHotkeysBound) return;
    window.__biotopHistoryHotkeysBound = true;
    document.addEventListener('keydown', (ev) => {
      const tag = (ev.target && ev.target.tagName) ? ev.target.tagName.toUpperCase() : '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || ev.target?.isContentEditable) {
        return;
      }
      const mod = ev.ctrlKey || ev.metaKey;
      if (!mod) return;
      const key = (ev.key || '').toLowerCase();
      if (key === 'z' && !ev.shiftKey) {
        ev.preventDefault();
        undo();
      } else if (key === 'y' || (key === 'z' && ev.shiftKey)) {
        ev.preventDefault();
        redo();
      }
    });
  }

  bindHotkeys();
  updateButtons();

  return {
    push,
    undo,
    redo,
    clear,
    updateButtons,
    isRestoring: () => restoring,
  };
}
