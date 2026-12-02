/* Tori UI document initialization. Component behavior lives in Lit elements. */
;(() => {
  const modeKey = "tori-ui-mode";
  const modes = ["auto", "light", "dark"];
  const applyMode = (mode) => {
    if (!modes.includes(mode)) return false;
    document.documentElement.dataset.toriUiMode = mode;
    return true;
  };
  try { applyMode(localStorage.getItem(modeKey)); } catch { /* Storage is optional. */ }
  window.addEventListener("tori-ui:mode", (event) => {
    const mode = event.detail?.mode;
    if (!applyMode(mode)) return;
    try { localStorage.setItem(modeKey, mode); } catch { /* Storage is optional. */ }
  });

  const previous = globalThis.ToriLiveReady;
  // import() rejects for network, parsing, and evaluation failures alike.
  const components = import(document.currentScript.dataset.toriUiComponents).catch((cause) => {
    throw new Error("Tori UI components could not be loaded", {cause});
  });
  globalThis.ToriLiveReady = Promise.all([previous, components]);
  // Report initialization failure even when the document has no LiveView root.
  globalThis.ToriLiveReady.catch((error) => console.error(error));
})();
