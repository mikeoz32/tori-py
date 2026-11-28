import {ToriElement} from "./base.js";
import {PhoenixController} from "./phoenix-controller.js";

// Components with a server identity compose the Phoenix bridge. Native controls
// keep using ToriElement without a transport dependency.
export class ToriLiveElement extends ToriElement {
  constructor() {
    super();
    this.phoenix = new PhoenixController(this);
  }
}
