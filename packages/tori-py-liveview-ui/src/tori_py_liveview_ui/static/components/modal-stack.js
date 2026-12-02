// Native top-layer order is document-owned presentation state. Keep the order
// of successful opens separately from DOM order when LiveView moves nodes.
const stacks = new WeakMap();

export const modalStackFor = (document) => {
  if (!stacks.has(document)) stacks.set(document, new ModalStack());
  return stacks.get(document);
};

class ModalStack {
  constructor() { this.dialogs = new Set(); }

  has(owner) { return this.dialogs.has(owner); }
  opened(owner) { this.dialogs.delete(owner); this.dialogs.add(owner); }
  closed(owner) { this.dialogs.delete(owner); }

  restore() {
    if (this.pending) return;
    this.pending = true;
    queueMicrotask(() => {
      this.pending = false;
      this.repair();
    });
  }

  repair() {
    for (const owner of this.dialogs) {
      if (!owner.isConnected || !owner.dialog?.open) this.closed(owner);
    }
    const open = [...this.dialogs];
    const first = open.findIndex((owner) => !owner.dialog.matches(":modal"));
    if (first === -1) return;
    const affected = open.slice(first).map((owner) => ({owner, focused: owner.focusedControl}));
    try {
      // Demote before reopening: an ancestor removal also demotes its children.
      for (const {owner} of affected) owner.prepareModalRestore();
      for (const {owner, focused} of affected) {
        owner.restoreModal(focused);
        if (owner.dialog.matches(":modal")) this.opened(owner);
        else this.closed(owner);
      }
    } finally {
      for (const {owner} of affected) owner.restoringModal = false;
    }
  }
}
