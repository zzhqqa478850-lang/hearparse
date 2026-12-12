/* HearParse · HTTP REST Helper & WebSocket Reconnect Dispatcher */
import { $, mergeState, showToast } from "./store.js";

let ws = null;
let wsHandlers = {};
let reconnectTimer = 0;

export async function api(url, opts = {}) {
  const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `请求失败 (${res.status})`);
  return data;
}

export function setLink(ok) {
  const el = $("linkState");
  if (!el) return;
  el.dataset.state = ok ? "ok" : "down";
  el.textContent = ok ? "本地服务" : "连接中断";
  el.title = ok ? "本地服务连接正常" : "与本地服务的连接已中断，正在重试";
}

export async function loadInitialState(onLoaded) {
  try {
    const data = await api("/api/state");
    mergeState(data);
    if (typeof onLoaded === "function") onLoaded(data);
  } catch (e) {
    showToast("加载状态失败：" + e.message, "err");
  }
}

export function connectWS(handlers) {
  if (handlers) wsHandlers = handlers;
  clearTimeout(reconnectTimer);
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onopen = () => setLink(true);
  ws.onmessage = (ev) => {
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch (_) {
      return;
    }
    const fn = wsHandlers && wsHandlers[msg.type];
    if (typeof fn === "function") fn(msg);
  };
  ws.onclose = () => {
    setLink(false);
    reconnectTimer = setTimeout(() => connectWS(), 2000);
  };
}
