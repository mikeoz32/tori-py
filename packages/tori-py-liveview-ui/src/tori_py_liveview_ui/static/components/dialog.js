import {ToriLiveElement} from "./live-element.js";

export class ToriDialog extends ToriLiveElement {
  connect() {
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
    this.listen(this, "focusin", (event) => {
      if (event.target instanceof Element && event.target.closest("dialog") === this.dialog) {
        this.focusedControl = event.target;
      }
    });
    this.listen(this, "close", (event) => {
      if (event.target !== this.dialog || this.dialog.open) return;
      const opener = this.restoreOpener ? this.opener : null;
      this.resetFocus();
      if (opener?.isConnected) opener.focus({preventScroll: true});
    }, {capture: true});
  }

  get dialog() { return this.querySelector(":scope > dialog"); }

  show() {
    const dialog = this.dialog;
    if (!dialog || !this.isConnected || dialog.matches(":modal")) return;
    const focused = dialog.open ? this.focusedControl : null;
    // DOM removal clears the top layer but retains open. Avoid emitting a
    // synthetic close event while restoring native modality after a move.
    if (dialog.open) {
      this.restoreOpener = true;
      dialog.removeAttribute("open");
    } else {
      this.opener = document.activeElement;
      this.restoreOpener = false;
    }
    dialog.showModal();
    if (focused?.isConnected && dialog.contains(focused)) focused.focus({preventScroll: true});
  }

  dismiss() {
    const dialog = this.dialog;
    if (dialog?.dataset.toriUiDismissible !== "false") {
      dialog?.querySelector("[data-tori-ui-dismiss]")?.click();
    }
  }

  updated() {
    const dialog = this.dialog;
    if (!dialog || !this.isConnected) return;
    const wanted = dialog.dataset.toriUiOpen;
    if (wanted === "false" && dialog.open) dialog.close();
    else if (wanted === "true" || dialog.open) this.show();
  }

  disconnect() {
    this.dialog?.close();
    this.resetFocus();
  }

  resetFocus() {
    this.focusedControl = null;
    this.opener = null;
    this.restoreOpener = false;
  }
}
