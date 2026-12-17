/*
 * Copy buttons: <button class="copy-btn" data-target="ELEMENT_ID">.
 * Copies the target's text (a textarea's value) to the clipboard.
 *
 * This runs in the click itself, not in a Dash callback, because browsers
 * only allow writing to the clipboard during a click. Pusula is served over
 * plain http, where navigator.clipboard does not exist, so the usual route
 * is the older select-and-copy one; the modern API is used when it exists.
 *
 * Feedback is a class on the button (copied / copy-failed) shown by CSS, so
 * the button's own text, which Dash owns, is never touched.
 */
(function () {
  function legacyCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.top = "0";
    ta.style.left = "-9999px";
    ta.style.fontSize = "16px";          // stops iOS zooming in
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    ta.setSelectionRange(0, text.length); // iOS needs the explicit range
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    document.body.removeChild(ta);
    if (window.getSelection) {
      window.getSelection().removeAllRanges();
    }
    return ok;
  }

  function flag(btn, ok) {
    btn.classList.remove("copied", "copy-failed");
    btn.classList.add(ok ? "copied" : "copy-failed");
    setTimeout(function () {
      btn.classList.remove("copied", "copy-failed");
    }, ok ? 1800 : 4000);
  }

  document.addEventListener("click", function (e) {
    var btn = e.target && e.target.closest ? e.target.closest(".copy-btn") : null;
    if (!btn) {
      return;
    }
    var el = document.getElementById(btn.getAttribute("data-target"));
    if (!el) {
      return;
    }
    var text = el.value !== undefined ? el.value : el.innerText;
    if (!text) {
      return;
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(
        function () { flag(btn, true); },
        function () { flag(btn, legacyCopy(text)); }
      );
    } else {
      flag(btn, legacyCopy(text));
    }
  });
})();
