import {ToriLiveElement} from "./live-element.js";
import {modalStackFor} from "./modal-stack.js";

export class ToriDialog extends ToriLiveElement {
  connect() {
    this.stack = modalStackFor(this.ownerDocument);
    this.listen(this, "tori-ui:open", (event) => {
      const dialog = this.dialog;
      if (event.target !== dialog && event.target !== this) return;
      this.show();
    });
    this.listen(this, "tori-ui:close", (event) => {
      if (event.target !== this.dialog && event.target !== this) return;
      this.dialog?.close();
    });
    this.listen(this, "cancel", (event) => {
      if (event.target !== this.dialog) return;
      event.preventDefault();
      this.dismiss();
    }, {capture: true});
    this.listen(this, "click", (event) => {
      const dialog = this.dialog;
      if (!(event.target instanceof Element) || event.target.closest("dialog") !== dialog) return;
      if (event.target === dialog) { this.dismiss(); return; }
      if (event.target.closest("[data-tori-ui-confirm-action]") && dialog.dataset.toriUiOpen === undefined) {
        this.later(() => dialog.close());
      }
    });
    this.observe(this, {childList: true, subtree: true, attributes: true,
      attributeFilter: ["data-tori-ui-open"]});
    this.listen(this, "beforetoggle", (event) => {
      if (event.target === this.dialog && event.newState === "open" && !this.restoringModal) {
        this.beginOpen();
      }
    }, {capture: true});
    this.listen(this, "focusin", (event) => {
      if (event.target instanceof Element && event.target.closest("dialog") === this.dialog) {
        this.focusedControl = event.target;
        if (!this.restoringModal && this.dialog.matches(":modal") && !this.stack.has(this)) {
          this.stack.opened(this);
        }
      }
    });
    this.listen(this, "close", (event) => {
      if (event.target !== this.dialog || this.dialog.open) return;
      const opener = this.restoreOpener ? this.opener : null;
      const active = this.ownerDocument.activeElement;
      const lostFocus = active === this.ownerDocument.body || this.dialog.contains(active);
      this.stack.closed(this);
      this.resetFocus();
      if (lostFocus && opener?.isConnected) opener.focus({preventScroll: true});
    }, {capture: true});
  }

  get dialog() { return this.querySelector(":scope > dialog"); }

  show() {
    const dialog = this.dialog;
    if (!dialog || !this.isConnected || dialog.matches(":modal")) return;
    if (dialog.open) {
      if (!this.stack.has(this)) this.stack.opened(this);
      this.stack.restore();
    } else {
      this.beginOpen();
      dialog.showModal();
      if (dialog.matches(":modal") && !this.stack.has(this)) this.stack.opened(this);
    }
  }

  beginOpen() {
    this.stack.closed(this);
    this.opener = this.ownerDocument.activeElement;
    this.restoreOpener = false;
  }

  prepareModalRestore() {
    this.restoringModal = true;
    this.restoreOpener = true;
    const dialog = this.dialog;
    if (dialog.matches(":modal")) {
      // A still-modal dialog above a moved one must leave the top layer too.
      // Reinsert the same node at the same position, without a close event.
      const parent = dialog.parentNode;
      const next = dialog.nextSibling;
      dialog.remove();
      parent.insertBefore(dialog, next);
    }
    dialog.removeAttribute("open");
  }

  restoreModal(focused) {
    const dialog = this.dialog;
    dialog.showModal();
    if (focused?.isConnected && dialog.contains(focused)) focused.focus({preventScroll: true});
  }

  dismiss() {
    const dialog = this.dialog;
    if (!dialog || dialog.dataset.toriUiDismissible === "false") return;
    const control = [...dialog.querySelectorAll("[data-tori-ui-dismiss]")]
      .find((button) => button.closest("dialog") === dialog);
    control?.click();
  }

  updated() {
    const dialog = this.dialog;
    // The initial Phoenix patch must install phx-mounted's ignored open
    // attribute before showModal() adds it to the server-owned element.
    if (!dialog || !this.isConnected || !this.phoenix.mounted) return;
    const wanted = dialog.dataset.toriUiOpen;
    if (wanted === "false" && dialog.open) dialog.close();
    else if (wanted === "true" || dialog.open) this.show();
  }

  disconnect() {
    this.stack.closed(this);
    this.dialog?.close();
    this.resetFocus();
  }

  resetFocus() {
    this.focusedControl = null;
    this.opener = null;
    this.restoreOpener = false;
  }
}
