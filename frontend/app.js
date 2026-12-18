"use strict";

const $ = (id) => document.getElementById(id);
let selectedFile = null;
let busy = false;

function showStatus(message, kind = "") {
  $("upload-status").hidden = false;
  $("upload-status").className = `status ${kind}`;
  $("status-text").textContent = message;
}

function selectFile(file) {
  if (busy) return;
  selectedFile = file || null;
  $("file-name").textContent = file ? file.name : "Drop a file here";
  $("file-detail").textContent = file
    ? `${new Intl.NumberFormat().format(file.size)} bytes · Click to choose a different file`
    : "or click to choose one from your device";
  $("upload-status").hidden = true;
}

$("file").addEventListener("change", () => selectFile($("file").files[0]));
for (const name of ["dragenter", "dragover", "dragleave", "drop"]) {
  $("drop-zone").addEventListener(name, (event) => {
    event.preventDefault();
    $("drop-zone").classList.toggle("dragging", name === "dragenter" || name === "dragover");
    if (name === "drop" && !busy) {
      const files = event.dataTransfer.files;
      if (files.length !== 1) {
        showStatus("Please drop one file at a time.", "error");
        return;
      }
      $("file").value = "";
      selectFile(files[0]);
    }
  });
}

async function checksum(file) {
  if (!globalThis.crypto?.subtle) {
    throw new Error("Open this page over HTTPS or localhost to calculate the file checksum.");
  }
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return btoa(String.fromCharCode(...new Uint8Array(digest)));
}

function uploadFile(info, file) {
  return new Promise((resolve, reject) => {
    const url = new URL(info.url);
    if (!["http:", "https:"].includes(url.protocol) || info.method !== "PUT") {
      reject(new Error("The backend returned an invalid upload destination."));
      return;
    }
    const request = new XMLHttpRequest();
    request.open(info.method, info.url);
    request.timeout = 15 * 60 * 1000;
    // Signed headers must be sent exactly as returned by the backend.
    for (const [name, value] of Object.entries(info.headers)) {
      request.setRequestHeader(name, value);
    }
    request.upload.onprogress = (event) => {
      if (!event.lengthComputable) return;
      const percent = Math.round(event.loaded / event.total * 100);
      $("upload-progress").value = percent;
      showStatus(percent === 100 ? "Upload sent. Waiting for storage…" : `Uploading… ${percent}%`);
    };
    request.onload = () => {
      if (request.status >= 200 && request.status < 300) resolve();
      else reject(new Error(`Storage rejected the upload (HTTP ${request.status}). Check the checksum and request a fresh upload link.`));
    };
    request.onerror = () => reject(new Error("Could not reach storage. Check its address and bucket CORS settings, then try again."));
    request.ontimeout = () => reject(new Error("The upload timed out. Please try again."));
    request.send(file);
  });
}

$("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy || !$("upload-form").reportValidity()) return;
  const className = $("class-name").value.trim();
  if (!className) { $("class-name").focus(); return; }
  if (!selectedFile) { showStatus("Choose a file first.", "error"); $("file").focus(); return; }
  const file = selectedFile;
  busy = true;
  for (const id of ["class-name", "week", "file", "upload-button"]) $(id).disabled = true;
  $("upload-button").textContent = "Uploading…";
  $("upload-progress").hidden = true;
  try {
    showStatus("Preparing your file…");
    const hash = await checksum(file);
    showStatus("Requesting an upload link…");
    const response = await fetch("/api/v1/uploads/", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify({ class_name: className, week: Number($("week").value), filename: file.name, checksum: hash }),
      signal: AbortSignal.timeout(30000),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      const detail = typeof body?.detail === "string" ? body.detail
        : Array.isArray(body?.detail) ? body.detail.map((item) => `${item.loc?.join(".")}: ${item.msg}`).join("; ") : "Please try again.";
      throw new Error(`Could not start upload (HTTP ${response.status}). ${detail}`);
    }
    const info = await response.json();
    if (!info.url || !info.headers || info.method !== "PUT") throw new Error("The backend returned an unexpected upload response.");
    $("upload-progress").hidden = false;
    $("upload-progress").value = 0;
    showStatus("Uploading…");
    await uploadFile(info, file);
    $("upload-progress").value = 100;
    showStatus("Verifying upload…");
    const completion = await fetch("/api/v1/uploads/complete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ class_name: className, week: Number($("week").value), filename: file.name, size: file.size }),
      signal: AbortSignal.timeout(30000),
    });
    if (!completion.ok) {
      const body = await completion.json().catch(() => null);
      const detail = typeof body?.detail === "string" ? ` ${body.detail}` : "";
      throw new Error(`File uploaded, but verification failed (HTTP ${completion.status}).${detail}`);
    }
    showStatus(`${file.name} uploaded successfully.`, "success");
    selectedFile = null;
    $("file").value = "";
    $("file-name").textContent = "Drop another file here";
    $("file-detail").textContent = "or click to choose one from your device";
  } catch (error) {
    $("upload-progress").hidden = true;
    showStatus(error.name === "TimeoutError" ? "The backend timed out. Please try again." : error.message, "error");
  } finally {
    busy = false;
    for (const id of ["class-name", "week", "file", "upload-button"]) $(id).disabled = false;
    $("upload-button").innerHTML = 'Upload file <span aria-hidden="true">↗</span>';
  }
});
