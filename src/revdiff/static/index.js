/* Upload page behaviour: dropzone feedback + XHR upload with progress. */
"use strict";

document.querySelectorAll(".drop").forEach(function (drop) {
  var input = drop.querySelector("input");
  var label = drop.querySelector(".file");
  function show() {
    var f = input.files[0];
    label.textContent = f ? f.name : "";
    drop.classList.toggle("filled", !!f);
  }
  input.addEventListener("change", show);
  ["dragenter", "dragover"].forEach(function (ev) {
    drop.addEventListener(ev, function () { drop.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (ev) {
    drop.addEventListener(ev, function () { drop.classList.remove("over"); });
  });
  show();
});

var form = document.getElementById("form");
form.addEventListener("submit", function (e) {
  var go = document.getElementById("go");
  var msg = document.getElementById("status");
  var bar = document.getElementById("bar");
  go.disabled = true;
  go.textContent = "Uploading…";
  msg.textContent = "Uploading both sets…";
  if (!window.XMLHttpRequest || !window.FormData) return;  /* plain form post */
  e.preventDefault();
  function mb(n) { return (n / 1048576).toFixed(0); }
  var xhr = new XMLHttpRequest();
  xhr.open("POST", form.getAttribute("action"));
  bar.classList.add("on");
  xhr.upload.onprogress = function (ev) {
    if (!ev.lengthComputable) return;
    var pct = Math.round(ev.loaded * 100 / ev.total);
    bar.firstElementChild.style.width = pct + "%";
    msg.textContent = "Uploading… " + pct + "% (" + mb(ev.loaded) + " of " +
      mb(ev.total) + " MB)";
  };
  xhr.upload.onload = function () {
    bar.firstElementChild.style.width = "100%";
    msg.textContent = "Upload complete — opening the comparison…";
  };
  xhr.onload = function () {
    if (xhr.status === 200 && xhr.responseURL &&
        xhr.responseURL.indexOf("/result/") >= 0) {
      window.location.href = xhr.responseURL;
    } else {  /* validation error: show the server's page with its message */
      document.open(); document.write(xhr.responseText); document.close();
    }
  };
  xhr.onerror = function () {
    go.disabled = false; go.textContent = "Compare revisions";
    bar.classList.remove("on");
    msg.textContent = "Upload failed — is the Plans Overlay server still running?";
  };
  xhr.send(new FormData(form));
});

window.addEventListener("pageshow", function () {
  var go = document.getElementById("go");
  go.disabled = false; go.textContent = "Compare revisions";
  document.getElementById("status").textContent = "";
});
