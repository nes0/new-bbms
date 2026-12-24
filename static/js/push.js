// "On your phone" on the notifications page (apps/notifications/push.py): turns notifications on or off for this
// device. The service worker (/sw.js, registered by install_app.js) shows them when they arrive.
(function () {
  var box = document.getElementById("push-devices");
  if (!box) return;
  var mine = JSON.parse(document.getElementById("push-endpoints").textContent || "[]");
  var message = box.querySelector("[data-push-message]");
  var csrf = (document.body.getAttribute("hx-headers") || "").match(/"X-CSRFToken":\s*"([^"]+)"/);
  csrf = csrf ? csrf[1] : "";

  function show(state) {
    box.querySelectorAll("[data-push]").forEach(function (el) { el.hidden = el.dataset.push !== state; });
  }
  function say(text) { message.textContent = text || ""; }

  function post(url, body) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify(body || {}),
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) throw new Error(data.error || "That didn't work. Please try again.");
        return data;
      });
    });
  }

  function key() {
    var raw = atob((box.dataset.key + "===".slice((box.dataset.key.length + 3) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, function (c) { return c.charCodeAt(0); });
  }

  var apple = /iphone|ipad|ipod/i.test(navigator.userAgent) ||
    (/macintosh/i.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  var installed = window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;

  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    show(apple && !installed ? "install" : "unsupported");
    return;
  }
  if (Notification.permission === "denied") { show("blocked"); return; }

  function worker() { return navigator.serviceWorker.register("/sw.js").then(function () { return navigator.serviceWorker.ready; }); }

  function refresh() {
    return worker().then(function (reg) { return reg.pushManager.getSubscription(); }).then(function (sub) {
      show(sub && mine.indexOf(sub.endpoint) !== -1 ? "on" : "off");
      return sub;
    });
  }

  function turnOn() {
    say("");
    return Notification.requestPermission().then(function (permission) {
      if (permission !== "granted") { show(permission === "denied" ? "blocked" : "off"); return; }
      return worker().then(function (reg) {
        return reg.pushManager.getSubscription().then(function (old) {
          // A subscription made with another key (the site's key changed) can't be used: start again.
          return old ? old.unsubscribe() : null;
        }).then(function () {
          return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key() });
        });
      }).then(function (sub) {
        return post(box.dataset.on, sub.toJSON()).then(function () {
          mine.push(sub.endpoint);
          show("on");
          say("Done. Try “Send a test”.");
        });
      });
    });
  }

  function turnOff() {
    say("");
    return worker().then(function (reg) { return reg.pushManager.getSubscription(); }).then(function (sub) {
      if (!sub) { show("off"); return; }
      return post(box.dataset.off, { endpoint: sub.endpoint }).then(function () { return sub.unsubscribe(); }).then(function () {
        mine = mine.filter(function (e) { return e !== sub.endpoint; });
        show("off");
        say("Notifications are off for this device.");
      });
    });
  }

  function test() {
    say("Sending…");
    return post(box.dataset.test).then(function (data) {
      say(data.reached ? "Sent. It should arrive in a few seconds." : "It couldn't be sent. Turn notifications off and on again.");
    });
  }

  box.addEventListener("click", function (event) {
    var button = event.target.closest("[data-push-action]");
    if (!button) return;
    button.disabled = true;
    var action = { on: turnOn, off: turnOff, test: test }[button.dataset.pushAction];
    action().catch(function (error) { say(error.message || "That didn't work. Please try again."); })
      .finally(function () { button.disabled = false; });
  });

  refresh().catch(function () { show("unsupported"); });
})();
