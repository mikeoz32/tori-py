// DOM connection and Phoenix mounting are separate lifetimes. Only this
// controller knows the transport API; components use its readiness and commands.
export class PhoenixController {
  constructor(host) {
    this.host = host;
    this.mounted = false;
    this.connected = false;
    host.addController(this);
  }

  get ready() {
    // Phoenix delays disconnected() while its loading indicator waits. Check
    // the underlying socket too so that interval cannot accept a submission.
    return this.mounted && this.connected && this.host.isConnected && this.hook.liveSocket.isConnected();
  }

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
    const connected = (value) => {
      this.connected = value;
      this.host.requestUpdate();
    };
    this.hook = globalThis.LiveView.createHook(this.host, {
      mounted: () => { this.mounted = true; connected(true); },
      updated: () => this.host.requestUpdate(),
      destroyed: () => { this.mounted = false; connected(false); },
      disconnected: () => connected(false),
      reconnected: () => connected(true),
    });
  }

  exec(command) {
    // Local Phoenix commands remain usable while the socket is disconnected.
    if (this.mounted && this.host.isConnected && command) this.hook.js().exec(command);
  }
}
