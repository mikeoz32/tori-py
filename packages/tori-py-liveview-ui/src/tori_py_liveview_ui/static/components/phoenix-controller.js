// DOM connection and Phoenix mounting are separate lifetimes. Only this
// controller knows the transport API; components use its readiness and commands.
export class PhoenixController {
  constructor(host) {
    this.host = host;
    this.mounted = false;
    host.addController(this);
  }

  get ready() { return this.mounted && this.host.isConnected; }

  hostConnected() {
    if (this.hook) return;
    if (globalThis.LiveView) this.attach();
    else {
      this.waiting = new AbortController();
      window.addEventListener("tori-live:ready", () => this.attach(), {
        once: true, signal: this.waiting.signal,
      });
    }
  }

  hostDisconnected() { this.waiting?.abort(); }

  attach() {
    const mounted = (value) => {
      this.mounted = value;
      this.host.requestUpdate();
    };
    this.hook = globalThis.LiveView.createHook(this.host, {
      mounted: () => mounted(true),
      updated: () => this.host.requestUpdate(),
      destroyed: () => mounted(false),
      disconnected: () => mounted(false),
      reconnected: () => mounted(true),
    });
  }

  exec(command) {
    if (this.ready && command) this.hook.js().exec(command);
  }
}
