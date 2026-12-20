/*
 * Fake fire-watch node: the metal shop's node for the fire watch after hot work (spec 05 §5.11), as the Raspberry
 * Pi one (the fire-watch-node repository) behaves, talking to BBMS through the v2 device API (docs/device-api-v2.md,
 * "Fire watch after hot work"). Plain JavaScript, no build step.
 *
 * What's "hardware" here:
 *   - a landscape panel showing the watch, coloured by its state;
 *   - the "Hot work" button, a fob reader (the bench's Fob box and "Tap") and a network LED;
 *   - current clamps and flame sensors: the bench's sliders and checkboxes, one per source BBMS describes at
 *     check-in. A clamp is read every second; hot work has ended once it's been below its threshold for 60 seconds
 *     (5 with "quick ended"), and the node reports the moment it dropped.
 * "Disk" (kept through power cuts) is localStorage: the key, the last watch, the offline fob list and the queue of
 * reports and checks waiting for BBMS. While BBMS can't be reached the node keeps time itself, accepts a check by
 * any listed fob once it's due, and sends the queue when BBMS is back.
 */
"use strict";

(() => {
  const API = "/api/devices/v2/";
  const FIRMWARE_VERSION = "fake-fire-watch-0.1";
  const POLL_SECONDS = 30;
  const RETRY_SECONDS = 15;
  const TOAST_SECONDS = 5;

  const $ = (id) => document.getElementById(id);

  // ---- Disk ------------------------------------------------------------------------------------------------------
  const disk = {
    get(name, fallback) {
      try {
        const value = localStorage.getItem("fakeFireWatch." + name);
        return value === null ? fallback : JSON.parse(value);
      } catch {
        return fallback;
      }
    },
    set(name, value) {
      try {
        localStorage.setItem("fakeFireWatch." + name, JSON.stringify(value));
      } catch {
        /* private window: the disk just doesn't persist */
      }
    },
    remove(name) {
      try {
        localStorage.removeItem("fakeFireWatch." + name);
      } catch {
        /* nothing to remove */
      }
    },
  };

  // ---- RAM -------------------------------------------------------------------------------------------------------
  let ram = null;
  let powered = false;
  let tickTimer = null;
  const bootId = Math.random().toString(16).slice(2, 8); // offline event ids are unique per boot

  function freshRam() {
    return {
      generation: (ram ? ram.generation : 0) + 1,
      booting: true,
      online: false,
      disabled: false,
      heartbeatSeconds: 300,
      nextCheckIn: Infinity,
      nextPoll: 0,
      etag: null,
      toast: null,
      sources: {}, // source -> {name, threshold, on, quietSince}
      watchMinutes: disk.get("watchMinutes", 60),
      seq: 0,
    };
  }

  const now = () => Date.now() / 1000;

  // Returns null if the power was cut while waiting; otherwise {ok, status, data, response}.
  async function api(method, path, body, { headers = {} } = {}) {
    const generation = ram.generation;
    const entry = logRequest(method, path, body);
    let result;
    if (!$("network").checked) {
      result = { ok: false, status: 0, data: null, response: null, error: "network unreachable (bench switch)" };
    } else {
      try {
        const response = await fetch(API + path, {
          method,
          headers: {
            Authorization: "Bearer " + $("key").value.trim(),
            ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
            ...headers,
          },
          body: body !== undefined ? JSON.stringify(body) : undefined,
          cache: "no-store",
        });
        let data = null;
        if ((response.headers.get("Content-Type") || "").includes("json")) data = await response.json().catch(() => null);
        result = { ok: response.status === 200 && data !== null, status: response.status, data, response };
      } catch (error) {
        result = { ok: false, status: 0, data: null, response: null, error: String(error) };
      }
    }
    logResponse(entry, result);
    if (!powered || !ram || ram.generation !== generation) return null;
    // A 4xx is BBMS answering (the node's fault, not the network's); anything else means carry on locally.
    ram.online = result.ok || result.status === 304 || (result.status >= 400 && result.status < 500);
    $("led").classList.toggle("on", ram.online);
    return result;
  }

  // ---- Request log -----------------------------------------------------------------------------------------------
  function logRequest(method, path, body) {
    const li = document.createElement("li");
    li.textContent = `${new Date().toLocaleTimeString("en-GB")}  ${method} ${path}`;
    if (body !== undefined) li.appendChild(pre("→ " + JSON.stringify(body)));
    $("log").prepend(li);
    while ($("log").children.length > 150) $("log").lastChild.remove();
    return li;
  }

  function logResponse(li, result) {
    let text = "← " + (result.status || "no response");
    if (result.error) text += "  " + result.error;
    else if (result.data) text += "  " + JSON.stringify(result.data, null, 1).replace(/\n\s*/g, " ");
    const line = pre(text);
    if (!result.ok && result.status !== 304) line.classList.add("bad");
    li.appendChild(line);
  }

  function logNote(text) {
    const li = document.createElement("li");
    li.textContent = new Date().toLocaleTimeString("en-GB") + "  " + text;
    $("log").prepend(li);
  }

  function pre(text) {
    const element = document.createElement("pre");
    element.textContent = text;
    return element;
  }

  // ---- Power, check-in, polling ----------------------------------------------------------------------------------
  async function powerOn() {
    powered = true;
    $("power").checked = true;
    ram = freshRam();
    $("panel").classList.remove("off");
    $("boot").hidden = false;
    $("boot").textContent = "Starting…";
    clearInterval(tickTimer);
    tickTimer = setInterval(tick, 1000);
    if (!$("key").value.trim()) {
      $("boot").textContent = "No API key: paste one on the bench";
      return;
    }
    await checkIn("boot");
    if (!ram) return;
    ram.booting = false;
    $("boot").hidden = true;
    render();
  }

  function powerOff() {
    powered = false;
    $("power").checked = false;
    clearInterval(tickTimer);
    tickTimer = null;
    if (ram) ram.generation += 1;
    $("panel").classList.add("off");
    $("led").classList.remove("on");
  }

  async function reboot() {
    powerOff();
    await new Promise((resolve) => setTimeout(resolve, 800));
    powerOn();
  }

  async function checkIn(event) {
    const result = await api("POST", "check-in", {
      event,
      firmware_version: FIRMWARE_VERSION,
      cache_version: disk.get("cacheVersion", null),
    });
    if (!result) return;
    if (!result.ok) {
      ram.nextCheckIn = Date.now() + RETRY_SECONDS * 1000;
      return;
    }
    const data = result.data;
    ram.heartbeatSeconds = data.heartbeat_seconds || ram.heartbeatSeconds;
    ram.nextCheckIn = Date.now() + ram.heartbeatSeconds * 1000;
    ram.nextPoll = Date.now() + POLL_SECONDS * 1000;
    const commands = data.commands || [];
    ram.disabled = commands.includes("disable");
    if (data.hot_work) configure(data.hot_work);
    takeWatch(data.fire_watch);
    if (data.cache_version && (data.cache_version !== disk.get("cacheVersion", null) || commands.includes("refresh_cache"))) {
      await refreshFobs();
    }
    if (commands.includes("purge_cache")) disk.set("fobs", []);
    if (commands.includes("reboot")) reboot();
  }

  function configure(hotWork) {
    ram.watchMinutes = hotWork.watch_minutes || 60;
    disk.set("watchMinutes", ram.watchMinutes);
    const fresh = {};
    for (const s of hotWork.sources || []) {
      const old = ram.sources[s.source];
      fresh[s.source] = {
        name: s.name,
        threshold: s.current_threshold_amps === null ? null : parseFloat(s.current_threshold_amps),
        on: old ? old.on : false,
        quietSince: old ? old.quietSince : null,
      };
    }
    ram.sources = fresh;
    drawSourceControls();
  }

  async function refreshFobs() {
    const result = await api("GET", "allowed-fobs");
    if (!result || !result.ok) return;
    const cards = new Set();
    for (const fob of result.data.fobs || []) {
      if (fob.card) cards.add(fob.card.replace(/^0+(?=.)/, ""));
      if (fob.tag) cards.add(fob.tag.toUpperCase());
    }
    disk.set("fobs", [...cards]);
    disk.set("cacheVersion", result.data.cache_version);
  }

  async function poll() {
    ram.nextPoll = Date.now() + POLL_SECONDS * 1000;
    const result = await api("GET", "fire-watch", undefined, { headers: ram.etag ? { "If-None-Match": ram.etag } : {} });
    if (!result) return;
    if (result.ok) {
      ram.etag = result.response.headers.get("ETag");
      takeWatch(result.data.fire_watch);
    } else if (result.status !== 304) {
      ram.etag = null;
      ram.nextPoll = Date.now() + RETRY_SECONDS * 1000;
    }
  }

  function takeWatch(watch) {
    disk.set("watch", watch || null);
    render();
  }

  // ---- Hot work --------------------------------------------------------------------------------------------------
  function quietSeconds() {
    return $("fast").checked ? 5 : 60;
  }

  // Called every second with each source's reading (the bench's slider or checkbox).
  function readSources() {
    for (const [source, s] of Object.entries(ram.sources)) {
      const input = document.querySelector(`[data-source="${source}"]`);
      if (!input) continue;
      const above = s.threshold === null ? input.checked : parseFloat(input.value) > s.threshold;
      if (above) {
        s.quietSince = null;
        if (!s.on) {
          s.on = true;
          report("started", source, now());
        }
      } else if (s.on) {
        if (s.quietSince === null) s.quietSince = now();
        else if (now() - s.quietSince >= quietSeconds()) {
          s.on = false;
          report("ended", source, s.quietSince); // it ended when the current dropped
          s.quietSince = null;
        }
      }
    }
    drawSourceStates();
  }

  async function pressButton() {
    if (!powered || !ram || ram.booting) return;
    await report("button", "", now());
    const due = watchState() && disk.get("watch", null).check_due_at;
    toast("Hot work noted", due ? `Fire check due at ${hhmm(due)}` : "Thanks", "ok");
  }

  async function report(event, source, at) {
    at = Math.floor(at);
    if (ram.online) {
      const result = await api("POST", "hot-work", { event, source, at });
      if (!result) return;
      if (result.ok) return takeWatch(result.data.fire_watch);
      if (result.status >= 400 && result.status < 500) return logNote(`BBMS refused the report: ${result.status}`);
    }
    enqueue({ type: "hot_work", event, source, occurred_at: at });
    guess(event, source, at);
  }

  // While offline, apply BBMS's rule to the node's own copy of the watch (05 §5.11).
  function guess(event, source, at) {
    const watch = { ...(disk.get("watch", null) || { started_at: at, sources: [], hot_work_by: null }) };
    const active = new Set(watch._active || []);
    if (event === "started") active.add(source);
    else {
      active.delete(source);
      const ended = Math.max(at, watch.hot_work_ended_at || at);
      watch.hot_work_ended_at = ended;
      watch.check_due_at = ended + ram.watchMinutes * 60;
    }
    watch._active = [...active];
    watch.state = active.size || !watch.check_due_at ? "hot_work" : "watching";
    takeWatch(watch);
  }

  async function skipAhead() {
    // A weld that started now and "ended" 61 minutes ago: BBMS takes the later of the two for the start of the
    // hour, so the check is due straight away. Only for trying the node out.
    if (!powered || !ram || ram.booting) return;
    if (watchState()) return toast("A watch is running", "This only starts a new one.", "refused");
    const source = Object.keys(ram.sources)[0] || "welder-1";
    await report("started", source, now());
    await report("ended", source, now() - 61 * 60);
    if (ram.sources[source]) ram.sources[source].on = false;
  }

  // ---- Fob taps --------------------------------------------------------------------------------------------------
  async function tap() {
    const card = $("card").value.trim();
    if (!powered || !ram || ram.booting || !card) return;
    flashReader();
    if (ram.disabled) return toast("This reader is switched off", "by an admin", "refused");
    if (ram.online || $("network").checked) {
      const result = await api("POST", "access", { card });
      if (!result) return;
      if (result.ok) {
        takeWatch(result.data.fire_watch);
        return showReply(result.data);
      }
      if (result.status === 400) return toast("Not a card number", card, "refused");
    }
    // BBMS can't be reached: accept the check if it's due and the fob is in the offline list (09 §9.7).
    if (watchState() !== "check_due") {
      return toast("Can't reach BBMS", "Your tap wasn't recorded. Try again shortly.", "unavailable");
    }
    const normal = /^\d+$/.test(card) ? card.replace(/^0+(?=.)/, "") : card.toUpperCase();
    if (!disk.get("fobs", []).includes(normal)) return toast("Fob not recognised", "", "refused");
    enqueue({ type: "fire_check", card, occurred_at: Math.floor(now()) });
    takeWatch(null);
    toast("Fire check recorded", "Thanks. BBMS will be told when it's back.", "ok");
  }

  function showReply(data) {
    const name = data.display_name || "";
    const watch = data.fire_watch || {};
    const due = watch.check_due_at ? `Fire check due at ${hhmm(watch.check_due_at)}.` : "";
    const messages = {
      fire_check_recorded: [`Thanks, ${name}`, "Fire check recorded.", "ok"],
      hot_work_noted: [`Thanks, ${name}`, due || "Noted as doing the hot work.", "ok"],
      too_early: ["Too early", due || "Hot work is still in progress.", "refused"],
      no_watch: ["No hot work", "Press the button before using a torch.", "refused"],
      unknown_fob: ["Fob not recognised", "", "refused"],
      fob_lost: ["This fob is reported lost", "", "refused"],
      device_disabled: ["This reader is switched off", "by an admin", "refused"],
    };
    toast(...(messages[data.reason] || ["Not recorded", data.reason || "", "refused"]));
  }

  function flashReader() {
    const ring = document.querySelector(".reader-ring");
    ring.classList.add("read");
    setTimeout(() => ring.classList.remove("read"), 400);
  }

  // ---- The offline queue -----------------------------------------------------------------------------------------
  function enqueue(event) {
    ram.seq += 1;
    disk.set("queue", [...disk.get("queue", []), { id: `${bootId}-${ram.seq}`, ...event }]);
    logNote(`queued ${event.type} (BBMS unreachable)`);
    drawQueue();
  }

  async function flush() {
    const queue = disk.get("queue", []).slice(0, 500);
    const result = await api("POST", "offline-events", { events: queue });
    if (!result || !result.ok) return;
    const answered = new Set((result.data.results || []).filter((r) => r.result).map((r) => r.id));
    disk.set("queue", disk.get("queue", []).filter((e) => !answered.has(e.id)));
    ram.etag = null;
    ram.nextPoll = 0; // BBMS's view of the watch, now
    drawQueue();
  }

  // ---- The once-a-second loop ------------------------------------------------------------------------------------
  let busy = false;

  async function tick() {
    if (!powered || !ram || ram.booting) return;
    if (ram.toast && Date.now() > ram.toast.until) ram.toast = null;
    render();
    if (busy) return;
    busy = true;
    try {
      readSources();
      if (Date.now() >= ram.nextCheckIn) await checkIn("heartbeat");
      else if (ram.online && disk.get("queue", []).length) await flush();
      else if (Date.now() >= ram.nextPoll) await poll();
    } finally {
      busy = false;
    }
  }

  // ---- The screen ------------------------------------------------------------------------------------------------
  function hhmm(unix) {
    return new Date(unix * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  }

  function watchState() {
    const watch = disk.get("watch", null);
    if (!watch) return null;
    // Due on the hour, whether or not BBMS has said so yet.
    if (watch.state === "watching" && watch.check_due_at && now() >= watch.check_due_at) return "check_due";
    return watch.state;
  }

  function toast(main, small, kind) {
    if (!ram) return;
    ram.toast = { main, small, kind, until: Date.now() + TOAST_SECONDS * 1000 };
    render();
  }

  function render() {
    if (!ram) return;
    $("clock").textContent = new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
    const state = watchState();
    const watch = disk.get("watch", null) || {};
    $("panel").className = "fw-panel" + (state ? " " + state : "") + (powered ? "" : " off");
    if (!state) {
      $("headline").textContent = "No hot work";
      $("detail").textContent = "Press the button before using a torch.";
    } else if (state === "hot_work") {
      $("headline").textContent = "Hot work in progress";
      $("detail").textContent = "Someone must stay for an hour after it ends.";
    } else if (state === "watching") {
      const minutes = Math.max(0, Math.ceil((watch.check_due_at - now()) / 60));
      $("headline").textContent = `Fire check due at ${hhmm(watch.check_due_at)}`;
      $("detail").textContent = `In ${minutes} min. Someone must stay until then.`;
    } else {
      $("headline").textContent = "Fire check due now";
      $("detail").textContent = "Look round the metal shop and the space, then tap your fob.";
    }
    $("offline").hidden = ram.online || ram.booting;
    $("skip").disabled = Boolean(state);
    const t = ram.toast;
    $("toast").hidden = !t;
    if (t) {
      $("toast").className = "fw-toast" + (t.kind === "ok" ? "" : " " + t.kind);
      $("toast-main").textContent = t.main;
      $("toast-small").textContent = t.small;
    }
  }

  // ---- The bench's clamps and sensors ----------------------------------------------------------------------------
  function drawSourceControls() {
    const box = $("sources");
    const entries = Object.entries(ram.sources);
    if (!entries.length) {
      box.innerHTML = '<p class="muted">None set up in BBMS for this node.</p>';
      return;
    }
    box.replaceChildren(
      ...entries.map(([source, s]) => {
        const div = document.createElement("div");
        div.className = "source";
        const head = document.createElement("div");
        head.className = "source-head";
        const label = document.createElement("span");
        const state = document.createElement("span");
        state.className = "source-state";
        state.dataset.stateFor = source;
        head.append(label, state);
        const input = document.createElement("input");
        input.dataset.source = source;
        if (s.threshold === null) {
          input.type = "checkbox";
          label.append(input, ` ${s.name} (${source}): flame seen`);
        } else {
          input.type = "range";
          input.min = "0";
          input.max = String(Math.max(60, s.threshold * 4));
          input.step = "0.5";
          input.value = "0";
          label.textContent = `${s.name} (${source}), threshold ${s.threshold} A: `;
          const amps = document.createElement("b");
          amps.textContent = "0 A";
          label.append(amps);
          input.addEventListener("input", () => (amps.textContent = `${input.value} A`));
        }
        div.append(head);
        if (input.type === "range") div.append(input);
        return div;
      }),
    );
    drawSourceStates();
  }

  function drawSourceStates() {
    for (const [source, s] of Object.entries(ram.sources)) {
      const element = document.querySelector(`[data-state-for="${source}"]`);
      if (!element) continue;
      const waiting = s.on && s.quietSince !== null;
      element.textContent = !s.on
        ? "off"
        : waiting
          ? `quiet ${Math.floor(now() - s.quietSince)} of ${quietSeconds()} s`
          : "hot work";
      element.classList.toggle("on", s.on);
    }
  }

  function drawQueue() {
    $("queued").textContent = String(disk.get("queue", []).length);
  }

  // ---- Wiring the page up ----------------------------------------------------------------------------------------
  // A link can carry the key after a "#" (browsers never send that part to the server): …/fake-fire-watch/#key=…
  const fromLink = new URLSearchParams(location.hash.slice(1));
  if (fromLink.get("key") && fromLink.get("key") !== disk.get("apiKey", "")) {
    disk.set("apiKey", fromLink.get("key"));
    disk.set("cacheVersion", null);
  }
  if (location.hash) history.replaceState(null, "", location.pathname);
  $("key").value = disk.get("apiKey", "");
  $("key").addEventListener("change", () => {
    disk.set("apiKey", $("key").value.trim());
    disk.set("cacheVersion", null);
    if (powered) reboot();
    else powerOn();
  });
  $("tap").addEventListener("click", tap);
  $("card").addEventListener("keydown", (event) => {
    if (event.key === "Enter") tap();
  });
  $("hot-work").addEventListener("click", pressButton);
  $("skip").addEventListener("click", skipAhead);
  $("power").addEventListener("change", () => ($("power").checked ? powerOn() : powerOff()));
  $("network").addEventListener("change", () => {
    if ($("network").checked && powered && ram && !ram.booting) ram.nextCheckIn = 0; // try BBMS again now
  });
  $("clearlog").addEventListener("click", () => ($("log").innerHTML = ""));
  $("forget").addEventListener("click", () => {
    for (const name of ["watch", "fobs", "queue", "cacheVersion"]) disk.remove(name);
    drawQueue();
    logNote("disk wiped: the queue, the fob list and the last watch");
    if (powered) reboot();
  });

  drawQueue();
  powerOn();
})();
