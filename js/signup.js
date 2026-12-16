/* Every signup form: sends the address without leaving the page and says what happened in the form's own
   status line (read out by screen readers). Without this script the form posts as normal and the server
   answers with /subscribe/?status=... */
(function () {
  if (!window.fetch || !window.FormData) return;
  var forms = document.querySelectorAll('form.signup[action="/api/subscribe"]');
  var SAY = {
    check: "Nearly done. Check your email and click the link to confirm.",
    invalid: "That email address does not look right. Check it and try again.",
    error: "Something went wrong. Try again in a minute.",
    missing: "Enter your email address first.",
  };

  for (var i = 0; i < forms.length; i++) wire(forms[i]);

  function wire(form) {
    var input = form.querySelector('input[type="email"]');
    var button = form.querySelector('button[type="submit"]');
    var status = form.querySelector(".signup-status");
    if (!input || !button || !status) return;
    var label = button.textContent;
    form.noValidate = true; /* the status line explains a problem in words instead of a browser bubble */

    function say(text, bad) {
      status.textContent = text;
      status.classList.toggle("is-error", !!bad);
    }

    input.addEventListener("input", function () {
      if (input.getAttribute("aria-invalid") === "true" && input.validity.valid) {
        input.removeAttribute("aria-invalid");
        say("", false);
      }
    });

    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      if (form.getAttribute("aria-busy") === "true") return;
      if (!input.value.trim() || !input.validity.valid) {
        input.setAttribute("aria-invalid", "true");
        input.setAttribute("aria-describedby", status.id || (status.id = "st-" + input.id));
        say(input.value.trim() ? SAY.invalid : SAY.missing, true);
        input.focus();
        return;
      }
      input.removeAttribute("aria-invalid");
      form.setAttribute("aria-busy", "true");
      button.disabled = true;
      button.textContent = "Sending";
      say("Sending…", false);

      fetch(form.action, {
        method: "POST",
        headers: { accept: "application/json" },
        body: new URLSearchParams(new FormData(form)),
        credentials: "same-origin",
      })
        .then(function (res) {
          return res.json().catch(function () { return { status: res.ok ? "check" : "error" }; });
        })
        .then(function (data) {
          var st = data && SAY[data.status] ? data.status : "error";
          say(SAY[st], st !== "check");
          if (st === "check") form.reset();
          if (st === "invalid") { input.setAttribute("aria-invalid", "true"); input.focus(); }
        })
        .catch(function () { say(SAY.error, true); })
        .then(function () {
          form.removeAttribute("aria-busy");
          button.disabled = false;
          button.textContent = label;
        });
    });
  }
})();
