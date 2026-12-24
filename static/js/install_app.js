// Installing the members' site on a phone (apps/core/pwa.py): registers the service worker, and on the home page
// offers "Install the app" (Android and desktop Chrome/Edge) or explains Add to Home Screen (iPhone, iPad).
(function () {
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () {});
    });
  }

  var DISMISSED = "install-app-dismissed";
  var box = document.getElementById("install-app");
  if (!box) return;

  var installed = window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
  var dismissed = false;
  try { dismissed = localStorage.getItem(DISMISSED) === "1"; } catch (e) {}
  if (installed || dismissed) return;

  var apple = /iphone|ipad|ipod/i.test(navigator.userAgent) ||
    (/macintosh/i.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  var prompt = null;

  function show(part) {
    box.querySelectorAll("[data-install]").forEach(function (el) { el.hidden = el.dataset.install !== part; });
    box.hidden = false;
  }

  if (apple) show("apple");

  window.addEventListener("beforeinstallprompt", function (event) {
    event.preventDefault();
    prompt = event;
    show("button");
  });

  window.addEventListener("appinstalled", function () { box.hidden = true; });

  box.querySelector("[data-install-button]").addEventListener("click", function () {
    if (!prompt) return;
    prompt.prompt();
    prompt.userChoice.finally(function () { prompt = null; box.hidden = true; });
  });

  box.querySelector("[data-install-dismiss]").addEventListener("click", function () {
    box.hidden = true;
    try { localStorage.setItem(DISMISSED, "1"); } catch (e) {}
  });
})();
