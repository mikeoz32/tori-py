import {ToriLiveElement} from "./live-element.js";
import {navigationIndex} from "./navigation.js";

export class ToriPopup extends ToriLiveElement {
  connect() {
    this.wasOpen = this.isOpen;
    this.observe(this, {attributes: true, attributeFilter: ["class"]});
    this.listen(this, "keydown", (event) => {
      if (!this.isOpen || !(event.target instanceof Element) || event.target.closest("tori-ui-popup") !== this) return;
      const trigger = this.querySelector("[aria-expanded]");
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        this.close();
        trigger?.focus();
        return;
      }
      const items = [...this.querySelectorAll('[role="menuitem"]:not(:disabled)')]
        .filter((item) => item.closest("tori-ui-popup") === this);
      if (!items.length) return;
      const index = items.indexOf(document.activeElement);
      const next = navigationIndex(event.key, index, items.length);
      if (next === null) return;
      event.preventDefault();
      items[next].focus();
    });
    this.listen(this, "click", (event) => {
      const chosen = event.target instanceof Element ? event.target.closest('[role="menuitem"]') : null;
      if (chosen?.closest("tori-ui-popup") !== this) return;
      this.later(() => { this.close(); this.querySelector("[aria-expanded]")?.focus(); });
    });
    this.listen(this, "focusout", (event) => {
      if (event.relatedTarget instanceof Node && !this.contains(event.relatedTarget)) this.close();
    });
  }

  get isOpen() { return this.classList.contains("tori-ui-popup--open"); }
  close() {
    if (this.isOpen) this.phoenix.exec(this.getAttribute("phx-click-away"));
  }
  updated() {
    if (this.isOpen && !this.wasOpen) {
      const panel = this.querySelector(".tori-ui-popup__panel");
      (panel?.querySelector('[role="menuitem"]:not(:disabled)') ?? panel)?.focus();
    }
    this.wasOpen = this.isOpen;
  }
}
