import {ToriLiveElement} from "./live-element.js";

export class ToriMode extends ToriLiveElement {
  connect() {
    this.listen(this, "click", (event) => {
      const option = event.target instanceof Element
        ? event.target.closest("[data-tori-ui-mode-value]") : null;
      if (!option || option.closest("tori-ui-mode") !== this) return;
      window.dispatchEvent(new CustomEvent("tori-ui:mode", {
        detail: {mode: option.dataset.toriUiModeValue},
      }));
    });
    this.observe(document.documentElement, {
      attributes: true, attributeFilter: ["data-tori-ui-mode"],
    });
  }

  updated() {
    const current = document.documentElement.dataset.toriUiMode ?? "auto";
    for (const option of this.querySelectorAll("[data-tori-ui-mode-value]")) {
      option.setAttribute("aria-pressed", String(option.dataset.toriUiModeValue === current));
    }
  }
}
