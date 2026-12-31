// Sounder tuning in the admin (templates/admin/equipment/equipment/sounder.html, spec 05 §5.4).
// Each change is sent to BBMS, which hands it to the reader at its next `POST sounder` call (every 2 seconds).
// The sweep is run here: the next note is sent once the reader says it played the last.
(function () {
  "use strict";
  const url = JSON.parse(document.getElementById("state-url").textContent);
  const pageTuning = JSON.parse(document.getElementById("tuning-on").textContent);
  const csrf = document.querySelector("[name=csrfmiddlewaretoken]").value;
  const $ = (id) => document.getElementById(id);
  const freq = $("frequency"), slider = $("frequency-slider"), volume = $("volume"), pattern = $("pattern");
  const sweepStatus = $("sweep-status");
  let state = null, filled = false, sweep = null;

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  function decibels(v) {
    if (v <= 0) return "silent";
    const db = 20 * Math.log10(v / 100);
    return v + "% (" + (v === 100 ? "full" : db.toFixed(1) + " dB") + ")";
  }
  function setting(hz, vol) { return hz == null ? "–" : hz + " Hz, " + vol + "%"; }
  function ago(ms) {
    const s = Math.max(0, Math.round((state.now - ms) / 1000));
    return s < 90 ? s + " s ago" : Math.round(s / 60) + " min ago";
  }
  function clampHz(value) {
    const v = Math.round(Number(value) / 10) * 10;
    return Math.min(Number(freq.max), Math.max(Number(freq.min), isNaN(v) ? Number(freq.min) : v));
  }

  function apply(data) {
    state = data;
    if (data.tuning !== pageTuning && !sweep) { window.location.reload(); return; }
    const t = data.trying, r = data.reader;
    if (t && !filled) {
      freq.value = slider.value = t.frequency_hz;
      volume.value = t.volume;
      pattern.value = t.pattern;
      filled = true;
    }
    $("volume-label").textContent = decibels(Number(volume.value));
    $("trying").textContent = data.tuning && t ? setting(t.frequency_hz, t.volume) : "–";
    $("played").textContent = r && r.played != null ? setting(r.frequency_hz, r.volume) : "–";
    $("called").textContent = r && r.called_at ? ago(r.called_at) : "never";
    if (data.tuning) {
      const until = new Date(data.until).toTimeString().slice(0, 5);
      const waiting = t && r && r.played !== t.play_id ? " Waiting for the reader to play the latest change." : "";
      const listening = r && r.called_at && data.now - r.called_at < 10000;
      $("status").textContent = "Tuning until " + until + "." +
        (listening ? waiting : " The reader isn't asking yet: tap a fob on it.");
    }
  }

  async function refresh() {
    try {
      const response = await fetch(url, { credentials: "same-origin" });
      if (response.ok) apply(await response.json());
    } catch (e) { /* try again next time */ }
  }

  async function send(change) {
    try {
      const response = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify(change),
      });
      const data = await response.json();
      if (data.now) apply(data);
      if (!response.ok) { sweepStatus.textContent = data.error || "Couldn't send that."; return null; }
      return data;
    } catch (e) {
      sweepStatus.textContent = "Couldn't reach BBMS.";
      return null;
    }
  }

  function setFrequency(hz) { freq.value = slider.value = hz; }

  slider.addEventListener("input", () => { freq.value = slider.value; });
  slider.addEventListener("change", () => send({ frequency_hz: Number(slider.value) }));
  freq.addEventListener("change", () => {
    setFrequency(clampHz(freq.value));
    send({ frequency_hz: Number(freq.value) });
  });
  volume.addEventListener("input", () => { $("volume-label").textContent = decibels(Number(volume.value)); });
  volume.addEventListener("change", () => send({ volume: Number(volume.value) }));
  pattern.addEventListener("change", () => send({ pattern: pattern.value }));
  $("play").addEventListener("click", () => send({ pattern: pattern.value, play: true }));

  async function runSweep() {
    let from = clampHz($("sweep-from").value), to = clampHz($("sweep-to").value);
    const step = Math.max(10, Math.round(Number($("sweep-step").value) / 10) * 10 || 50);
    if (from > to) [from, to] = [to, from];
    const notes = [];
    for (let hz = from; hz <= to; hz += step) notes.push(hz);
    sweep = { stopped: false };
    $("sweep").disabled = true;
    $("sweep-stop").disabled = false;
    for (let i = 0; i < notes.length && !sweep.stopped; i++) {
      setFrequency(notes[i]);
      const data = await send({ frequency_hz: notes[i], pattern: pattern.value, play: true });
      if (!data) break;
      const id = data.trying.play_id;
      sweepStatus.textContent = "Note " + (i + 1) + " of " + notes.length + ": " + notes[i] + " Hz";
      while (!sweep.stopped) {
        await sleep(500);
        await refresh();
        if (!state.tuning) { sweep.stopped = true; break; }
        if (state.reader && state.reader.played != null && state.reader.played >= id) break;
      }
    }
    const stoppedEarly = sweep.stopped;
    sweep = null;
    $("sweep").disabled = false;
    $("sweep-stop").disabled = true;
    if (!state.tuning) { window.location.reload(); return; }
    const last = state.reader && state.reader.frequency_hz;
    if (stoppedEarly && last) {
      setFrequency(last);
      await send({ frequency_hz: last, pattern: pattern.value, play: true });
      sweepStatus.textContent = "Stopped at " + last + " Hz, the note last played. Save to keep it.";
    } else if (!stoppedEarly) {
      sweepStatus.textContent = "Sweep finished. Choose the loudest note and Save.";
    }
  }
  $("sweep").addEventListener("click", runSweep);
  $("sweep-stop").addEventListener("click", () => { if (sweep) sweep.stopped = true; });

  refresh();
  setInterval(() => { if (!sweep) refresh(); }, 1000);
})();
