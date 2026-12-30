(() => {
  "use strict";

  const JSON_HEADERS = { "Content-Type": "application/json", "X-Cardiag-Request": "1" };
  const SVG_NS = "http://www.w3.org/2000/svg";
  const HISTORY_MAX = 300;
  const ARC_START = 135;
  const ARC_SWEEP = 270;
  const ARM_SECONDS = 6;
  const POLL_MS = 1000;

  const DIALS = [
    { key: "rpm", label: "Engine speed", unit: "rpm", min: 0, max: 7000, decimals: 0,
      tone: (v) => (v > 6500 ? "alert" : v > 5500 ? "warn" : "") },
    { key: "coolant", label: "Coolant", unit: "\u00b0C", min: 40, max: 120, decimals: 0,
      tone: (v) => (v >= 110 ? "alert" : v >= 100 ? "warn" : "") },
    { key: "voltage", label: "Control voltage", unit: "V", min: 10, max: 16, decimals: 1,
      tone: (v, live) => {
        const rpm = live.rpm && live.rpm.value;
        if (!rpm || rpm < 300) return "";
        if (v > 15 || v < 12) return "alert";
        return v < 13.2 ? "warn" : "";
      } },
    { key: "load", label: "Engine load", unit: "%", min: 0, max: 100, decimals: 0, tone: () => "" },
  ];

  const TILE_KEYS = ["speed", "intake", "throttle", "maf", "stft1", "ltft1", "stft2", "ltft2", "fuel", "runtime"];

  const SEVERITY = {
    ok: { label: "OK", cls: "ok" },
    info: { label: "Info", cls: "info" },
    warn: { label: "Check", cls: "warn" },
    alert: { label: "Act now", cls: "alert" },
  };

  const HEALTH = {
    ok: "No problems found",
    attention: "Needs attention",
    action: "Action needed",
    waiting: "Waiting for the car to respond",
    idle: "Connect an adapter to start",
  };

  const $ = (id) => document.getElementById(id);
  const els = {
    chip: $("link-chip"), port: $("port"), portHint: $("port-hint"),
    connect: $("connect"), disconnect: $("disconnect"),
    adapter: $("f-adapter"), protocol: $("f-protocol"), vin: $("f-vin"), year: $("f-year"),
    origin: $("f-origin"), notice: $("notice"), problem: $("problem"),
    health: $("health"), healthText: $("health-text"),
    findings: $("findings"), readiness: $("readiness"), dials: $("dials"), tiles: $("tiles"),
    updated: $("updated"), codes: $("codes"), clear: $("clear"), clearNote: $("clear-note"),
    trend: $("trend"),
  };

  let lastState = null;
  let busy = false;
  let armTimer = null;
  let connectionProblem = "";  // the local app stopped answering
  let actionProblem = "";      // the last button press failed

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attrs || {})) node.setAttribute(name, value);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function svg(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [name, value] of Object.entries(attrs || {})) node.setAttribute(name, String(value));
    return node;
  }

  function arcPath(cx, cy, r, startDeg, endDeg) {
    const point = (deg) => {
      const rad = (deg * Math.PI) / 180;
      return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
    };
    const [x1, y1] = point(startDeg);
    const [x2, y2] = point(endDeg);
    const large = endDeg - startDeg > 180 ? 1 : 0;
    return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r} ${r} 0 ${large} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
  }

  async function api(path, options) {
    const response = await fetch(path, { cache: "no-store", ...(options || {}) });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
    return body;
  }

  function post(path, payload) {
    return api(path, { method: "POST", headers: JSON_HEADERS, body: JSON.stringify(payload || {}) });
  }

  function renderProblem() {
    els.problem.textContent = connectionProblem || actionProblem;
  }

  function renderChip(state) {
    let text = "Not connected";
    let cls = "chip";
    if (state.connecting) {
      text = "Connecting\u2026";
      cls = "chip connecting";
    } else if (state.connected) {
      text = state.simulated ? `Simulated adapter \u00b7 ${state.link}` : state.link;
      cls = "chip connected";
    }
    els.chip.textContent = text;
    els.chip.className = cls;
  }

  function renderFacts(state) {
    const vin = state.vin;
    els.adapter.textContent = state.adapter || (state.connected ? "Unknown" : "Not connected");
    els.protocol.textContent = state.protocol || "\u2014";
    els.vin.textContent = vin ? vin.vin : "\u2014";
    els.year.textContent = vin && vin.model_year ? String(vin.model_year) : "\u2014";
    const origin = vin ? [vin.manufacturer, vin.region].filter(Boolean).join(", ") : "";
    els.origin.textContent = origin || "\u2014";
  }

  function renderHealth(state) {
    const key = state.connected ? state.health : "idle";
    els.health.className = `health-state ${key}`;
    els.healthText.textContent = HEALTH[key] || HEALTH.idle;
  }

  function renderFindings(findings) {
    els.findings.replaceChildren();
    for (const finding of findings) {
      const severity = SEVERITY[finding.severity] || SEVERITY.info;
      const body = el("div");
      body.append(el("strong", {}, finding.title), el("p", { class: "finding-detail" }, finding.detail));
      const item = el("li", { class: "finding" });
      item.append(el("span", { class: `tag ${severity.cls}` }, severity.label), body);
      els.findings.appendChild(item);
    }
  }

  function prettyName(name) {
    const text = String(name).replace(/_/g, " ").toLowerCase();
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  function renderReadiness(monitors) {
    els.readiness.replaceChildren();
    const available = monitors.filter((monitor) => monitor.available);
    if (!available.length) {
      els.readiness.appendChild(el("li", { class: "unsupported" }, "No monitor data yet"));
      return;
    }
    for (const monitor of available) {
      const item = el("li", { class: monitor.complete ? "complete" : "incomplete" });
      item.append(
        el("span", {}, prettyName(monitor.name)),
        el("span", {}, monitor.complete ? "complete" : "not complete"),
      );
      els.readiness.appendChild(item);
    }
  }

  function buildDial(spec, live) {
    const size = 150;
    const cx = size / 2;
    const cy = 74;
    const r = 58;
    const reading = live[spec.key];
    const value = reading ? reading.value : null;
    const box = el("div", { class: "dial" });
    const graphic = svg("svg", { viewBox: `0 0 ${size} 130`, role: "img", "aria-label": spec.label });
    graphic.appendChild(svg("path", { d: arcPath(cx, cy, r, ARC_START, ARC_START + ARC_SWEEP), class: "dial-track" }));
    if (value !== null && value !== undefined) {
      const fraction = Math.min(1, Math.max(0, (value - spec.min) / (spec.max - spec.min)));
      const end = ARC_START + ARC_SWEEP * fraction;
      const tone = spec.tone(value, live);
      graphic.appendChild(svg("path", {
        d: arcPath(cx, cy, r, ARC_START, Math.max(ARC_START + 0.5, end)),
        class: `dial-value ${tone}`.trim(),
      }));
      const rad = (end * Math.PI) / 180;
      graphic.appendChild(svg("line", {
        x1: cx, y1: cy,
        x2: (cx + (r - 14) * Math.cos(rad)).toFixed(2), y2: (cy + (r - 14) * Math.sin(rad)).toFixed(2),
        class: "dial-needle",
      }));
    }
    graphic.appendChild(svg("circle", { cx, cy, r: 5, class: "dial-hub" }));
    box.appendChild(graphic);
    const text = value === null || value === undefined ? "n/a" : value.toFixed(spec.decimals);
    box.appendChild(el("div", { class: "dial-number" }, text));
    box.appendChild(el("div", { class: "dial-unit" }, spec.unit));
    box.appendChild(el("div", { class: "dial-label" }, spec.label));
    return box;
  }

  function renderDials(live) {
    els.dials.replaceChildren(...DIALS.map((spec) => buildDial(spec, live)));
  }

  function renderTiles(live) {
    els.tiles.replaceChildren();
    for (const key of TILE_KEYS) {
      const item = live[key];
      if (!item) continue;
      let text = "n/a";
      if (item.value !== null && item.value !== undefined) {
        text = key === "runtime"
          ? `${Math.floor(item.value / 60)} min`
          : `${item.value.toFixed(item.decimals)} ${item.unit}`;
      }
      const tile = el("div", { class: "tile" });
      tile.append(el("div", { class: "tile-label" }, item.label), el("div", { class: "tile-value" }, text));
      els.tiles.appendChild(tile);
    }
  }

  function renderCodes(stored, pending) {
    els.codes.replaceChildren();
    const rows = [
      ...stored.map((row) => ({ ...row, where: "Stored" })),
      ...pending.map((row) => ({ ...row, where: "Pending" })),
    ];
    if (!rows.length) {
      const cell = el("td", { colspan: "3", class: "muted" }, "No stored or pending codes");
      els.codes.appendChild(el("tr", {})).appendChild(cell);
      return;
    }
    for (const row of rows) {
      const severity = SEVERITY[row.severity] || SEVERITY.info;
      const line = el("tr");
      line.append(
        el("td", {}, row.code),
        el("td", {}, row.text || "No description"),
        el("td", {}),
      );
      line.lastChild.appendChild(el("span", { class: `tag ${severity.cls}` }, row.where));
      els.codes.appendChild(line);
    }
  }

  function renderTrend(history) {
    els.trend.replaceChildren();
    const width = 640;
    const height = 220;
    const pad = 8;
    for (const fraction of [0.25, 0.5, 0.75]) {
      const y = pad + fraction * (height - 2 * pad);
      els.trend.appendChild(svg("line", { x1: 0, x2: width, y1: y, y2: y, class: "grid" }));
    }
    const series = [
      { key: "rpm", min: 0, max: 7000, cls: "series-rpm" },
      { key: "coolant", min: 40, max: 120, cls: "series-coolant" },
    ];
    for (const line of series) {
      let path = "";
      history.forEach((point, index) => {
        const value = point[line.key];
        if (value === null || value === undefined) return;
        const x = (index / (HISTORY_MAX - 1)) * width;
        const fraction = Math.min(1, Math.max(0, (value - line.min) / (line.max - line.min)));
        const y = height - pad - fraction * (height - 2 * pad);
        path += `${path ? " L" : "M"} ${x.toFixed(1)} ${y.toFixed(1)}`;
      });
      if (path) els.trend.appendChild(svg("path", { d: path, class: `series ${line.cls}` }));
    }
  }

  function render(state) {
    lastState = state;
    renderChip(state);
    els.connect.disabled = state.connected || state.connecting || busy;
    els.disconnect.disabled = !state.connected || busy;
    els.clear.disabled = !state.connected || busy;
    els.notice.textContent = state.error || state.message || "";
    els.notice.className = state.error ? "notice error" : "notice";
    renderFacts(state);
    renderHealth(state);
    renderReadiness(state.readiness || []);
    renderFindings(state.findings || []);
    renderDials(state.live || {});
    renderTiles(state.live || {});
    renderCodes(state.stored || [], state.pending || []);
    renderTrend(state.history || []);
    els.updated.textContent = state.updated ? `Updated ${state.updated.slice(11)}` : "";
    renderProblem();
  }

  async function refresh() {
    if (busy) return;
    try {
      const state = await api("/api/state");
      connectionProblem = "";
      render(state);
    } catch (error) {
      connectionProblem = `Lost contact with the local app (${error.message}). Retrying.`;
      renderProblem();
    }
  }

  async function runAction(action, interimChip) {
    busy = true;
    actionProblem = "";
    if (interimChip) {
      els.chip.textContent = interimChip;
      els.chip.className = "chip connecting";
    }
    let state = null;
    try {
      state = await action();
    } catch (error) {
      actionProblem = error.message;
    }
    busy = false;
    if (state) render(state);
    else if (lastState) render(lastState);
    else renderProblem();
  }

  function disarmClear() {
    clearTimeout(armTimer);
    armTimer = null;
    els.clear.textContent = "Clear codes";
    els.clear.classList.remove("armed");
    els.clearNote.textContent = "";
  }

  function onClearClick() {
    if (armTimer === null) {
      els.clear.textContent = "Confirm clear";
      els.clear.classList.add("armed");
      els.clearNote.textContent = `Press again within ${ARM_SECONDS} seconds to erase the codes.`;
      armTimer = setTimeout(disarmClear, ARM_SECONDS * 1000);
      return;
    }
    disarmClear();
    runAction(() => post("/api/clear-codes", { confirm: "CLEAR" }));
  }

  async function loadPorts() {
    try {
      const { ports } = await api("/api/ports");
      els.port.replaceChildren(...ports.map((port) => el("option", { value: port.path }, port.label)));
      const hardware = ports.some((port) => port.path !== "simulator");
      els.portHint.textContent = hardware
        ? "Pick the adapter, then connect. Ignition on is enough; the engine can stay off."
        : "No serial adapter found. Plug one in and reload this page. The simulated adapter works without hardware.";
    } catch (error) {
      connectionProblem = `Could not list adapters: ${error.message}`;
      renderProblem();
    }
  }

  els.connect.addEventListener("click", () => {
    runAction(() => post("/api/connect", { port: els.port.value }), "Connecting\u2026");
  });
  els.disconnect.addEventListener("click", () => {
    runAction(() => post("/api/disconnect"));
  });
  els.clear.addEventListener("click", onClearClick);

  loadPorts().then(refresh);
  setInterval(refresh, POLL_MS);
})();
