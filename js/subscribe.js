/* /subscribe/: shows the message that matches ?status=, and the unsubscribe form for ?status=leave. */
(function () {
  var params = new URLSearchParams(location.search);
  var status = params.get("status");
  if (!status) return;
  var neutral = document.querySelector("[data-neutral]");
  var signup = document.querySelector("[data-signup]");
  var leave = document.querySelector("[data-leave]");

  if (status === "leave") {
    if (!leave) return;
    var t = leave.querySelector('input[name="t"]');
    if (t) t.value = params.get("t") || "";
    leave.hidden = false;
    if (signup) signup.hidden = true;
    if (neutral) neutral.hidden = true;
    return;
  }

  var msgs = document.querySelectorAll("[data-status]");
  var shown = false;
  for (var i = 0; i < msgs.length; i++) {
    if (msgs[i].getAttribute("data-status") === status) {
      msgs[i].hidden = false;
      shown = true;
    }
  }
  if (!shown) return;
  if (neutral) neutral.hidden = true;
  /* Once confirmed or unsubscribed there is nothing left to fill in. */
  if ((status === "confirmed" || status === "left") && signup) signup.hidden = true;
})();
