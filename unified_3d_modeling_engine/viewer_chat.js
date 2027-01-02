/* ---- inside a chat: the host answers over messages (MCP Apps). The page brings open(data) and fail(words). ---- */
"use strict";
let id = 0, asked = false; const open_ = new Map(), host = window.parent;
const tell = (method, params) => host.postMessage({ jsonrpc: "2.0", method, params }, "*");
const ask = (method, params) => new Promise((yes, no) => { open_.set(++id, [yes, no]); host.postMessage({ jsonrpc: "2.0", id, method, params }, "*"); });
function around(c) {
  if (!c) return;
  if (c.theme) document.documentElement.style.colorScheme = c.theme;
  if (c.availableDisplayModes) document.getElementById("full").hidden = !c.availableDisplayModes.includes("fullscreen");
  if (c.displayMode) { const f = c.displayMode === "fullscreen"; document.body.classList.toggle("full", f); document.getElementById("full").textContent = f ? "Back to the chat" : "Full screen"; }
}
async function fetchFile(which) {
  if (asked) return; asked = true;
  const args = { kind: KIND }; for (const k of ["path", "job_id", "file"]) if (which[k] != null) args[k] = which[k];
  try {
    let text = "", parts = 1;
    for (let n = 0; n < parts; n++) {
      const r = await ask("tools/call", { name: "viewer_data", arguments: { ...args, part: n } }), said = r.content.find(c => c.type === "text").text;
      if (r.isError) throw new Error(said);
      const p = JSON.parse(said); text += p.text; parts = p.parts;
    }
    open(JSON.parse(text));
  } catch (e) { fail("It can't be shown here.\n" + e.message); }
}
function chat() {
  document.body.classList.add("chat");
  window.addEventListener("message", e => {
    if (e.source !== host || !e.data || e.data.jsonrpc !== "2.0") return;
    const m = e.data;
    if (m.method === undefined) { const w = open_.get(m.id); if (w) { open_.delete(m.id); m.error ? w[1](new Error(m.error.message)) : w[0](m.result); } return; }
    if (m.method === "ui/notifications/tool-input") fetchFile(m.params.arguments || {});
    else if (m.method === "ui/notifications/tool-result") { if (m.params.isError && !asked) { asked = true; fail(m.params.content.map(c => c.text || "").join("\n")); } }
    else if (m.method === "ui/notifications/host-context-changed") around(m.params);
    else if (m.id !== undefined) host.postMessage({ jsonrpc: "2.0", id: m.id, result: {} }, "*");
  });
  document.getElementById("full").onclick = () => ask("ui/request-display-mode", { mode: document.body.classList.contains("full") ? "inline" : "fullscreen" }).then(r => around({ displayMode: r.mode }), () => {});
  ask("ui/initialize", { protocolVersion: "2026-01-26", appInfo: { name: "unified-3d-viewer", version: "1.0.0" }, appCapabilities: { availableDisplayModes: ["inline", "fullscreen"] } })
    .then(r => { around(r.hostContext); tell("ui/notifications/initialized", {}); tell("ui/notifications/size-changed", { width: document.body.scrollWidth, height: 560 }); }, e => fail(e.message));
}
function start(nothing) {
  const inside = document.getElementById("data").textContent.trim();
  if (location.hash === "#picture") document.querySelector("header").hidden = document.querySelector("footer").hidden = true;
  if (inside) open(JSON.parse(inside));
  else if (host !== window) chat();
  else fail(nothing);
}
