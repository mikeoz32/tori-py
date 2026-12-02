import {ToriLiveElement} from "./live-element.js";

export class ToriAppShell extends ToriLiveElement {
  connect() {
    this.listen(window, "phx:navigate", () => {
      if (!this.classList.contains("tori-ui-app-shell--sidebar-open")) return;
      const command = this.getAttribute("phx-window-keydown");
      this.phoenix.exec(command);
    });
  }
}
