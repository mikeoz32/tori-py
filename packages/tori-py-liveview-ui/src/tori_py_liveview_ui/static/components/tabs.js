import {ToriLiveElement} from "./live-element.js";
import {navigationIndex} from "./navigation.js";

export class ToriTabs extends ToriLiveElement {
  connect() {
    this.listen(this, "keydown", (event) => {
      const tabs = [...this.querySelectorAll('[role="tab"]')]
        .filter((tab) => tab.closest("tori-ui-tabs") === this);
      const index = tabs.indexOf(document.activeElement);
      if (index === -1) return;
      const next = navigationIndex(event.key, index, tabs.length, "horizontal");
      if (next === null) return;
      event.preventDefault();
      tabs[next].focus();
      tabs[next].click();
    });
  }
}
