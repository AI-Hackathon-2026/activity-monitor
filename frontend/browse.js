"use strict";

const $ = (id) => document.getElementById(id);
let selectionVersion = 0;
let downloadVersion = 0;

function status(message, error = false) {
  $("browse-status").textContent = message;
  $("browse-status").classList.toggle("error", error);
}

function resetSelect(id, message) {
  const option = document.createElement("option");
  option.value = "";
  option.textContent = message;
  $(id).replaceChildren(option);
  $(id).disabled = true;
}

function fillSelect(id, values, placeholder, format = String) {
  resetSelect(id, placeholder);
  for (const value of values) {
    const option = document.createElement("option");
    option.value = String(value);
    option.textContent = format(value);
    $(id).append(option);
  }
  $(id).disabled = values.length === 0;
}

function clearFiles() {
  $("file-list").replaceChildren();
  $("file-list").setAttribute("aria-busy", "false");
  $("file-count").textContent = "0";
  $("download-status").hidden = true;
  downloadVersion++;
}

async function api(path, query = {}) {
  const response = await fetch(`/api/v1/${path}?${new URLSearchParams(query)}`, {
    signal: AbortSignal.timeout(15000),
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `Request failed (HTTP ${response.status}).`);
  }
  return response.json();
}

function errorMessage(error) {
  return error.name === "TimeoutError" ? "The backend timed out. Try Refresh."
    : `${error.message} Try Refresh.`;
}

async function loadClasses() {
  const version = ++selectionVersion;
  const previousClass = $("browse-class").value;
  const previousWeek = $("browse-week").value;
  clearFiles();
  resetSelect("browse-class", "Loading classes…");
  resetSelect("browse-week", "Choose a class first");
  status("Loading classes…");
  try {
    const result = await api("classes/");
    if (version !== selectionVersion) return;
    fillSelect("browse-class", result.class_names, "Choose a class");
    if (!result.class_names.length) {
      status("No classes yet. Upload a file to get started.");
    } else if (result.class_names.includes(previousClass)) {
      $("browse-class").value = previousClass;
      await loadWeeks(previousWeek);
    } else {
      status("Choose a class to see its available weeks.");
    }
  } catch (error) {
    if (version !== selectionVersion) return;
    resetSelect("browse-class", "Classes unavailable");
    status(errorMessage(error), true);
  }
}

async function loadWeeks(previousWeek = "") {
  const version = ++selectionVersion;
  const className = $("browse-class").value;
  clearFiles();
  resetSelect("browse-week", className ? "Loading weeks…" : "Choose a class first");
  if (!className) { status("Choose a class to see its available weeks."); return; }
  status("Loading weeks…");
  try {
    const result = await api("weeks/", { class_name: className });
    if (version !== selectionVersion) return;
    fillSelect("browse-week", result.weeks, "Choose a week", (week) => `Week ${week}`);
    if (!result.weeks.length) {
      status("No weeks available for this class yet.");
    } else if (result.weeks.map(String).includes(previousWeek)) {
      $("browse-week").value = previousWeek;
      await loadFiles();
    } else {
      status("Choose a week to see its files.");
    }
  } catch (error) {
    if (version !== selectionVersion) return;
    resetSelect("browse-week", "Weeks unavailable");
    status(errorMessage(error), true);
  }
}

async function downloadFile(button, className, week, filename) {
  const version = ++downloadVersion;
  const selection = selectionVersion;
  button.disabled = true;
  $("download-status").hidden = false;
  $("download-status").textContent = `Preparing ${filename}…`;
  $("download-status").classList.remove("error");
  try {
    // Generate a new link on each click so previously expired links are never reused.
    const info = await api("files/download", { class_name: className, week, filename });
    if (version !== downloadVersion || selection !== selectionVersion) return;
    const url = new URL(info.download_url);
    if (!["http:", "https:"].includes(url.protocol)) throw new Error("Invalid download URL.");
    const link = document.createElement("a");
    link.href = url.href;
    link.rel = "noopener noreferrer";
    link.referrerPolicy = "no-referrer";
    document.body.append(link);
    link.click();
    link.remove();
    $("download-status").textContent = `Download requested for ${filename}.`;
  } catch (error) {
    if (version !== downloadVersion || selection !== selectionVersion) return;
    $("download-status").textContent = `${error.message} Click the file to retry.`;
    $("download-status").classList.add("error");
  } finally {
    button.disabled = false;
  }
}

async function loadFiles() {
  const version = ++selectionVersion;
  const className = $("browse-class").value;
  const week = $("browse-week").value;
  clearFiles();
  $("file-list").setAttribute("aria-busy", "false");
  if (!className || !week) { status("Choose a class and week to see files."); return; }
  status("Loading files…");
  $("file-list").setAttribute("aria-busy", "true");
  try {
    const result = await api("files/", { class_name: className, week });
    if (version !== selectionVersion) return;
    const names = [...new Set(result.filenames)].sort((a, b) => a.localeCompare(b));
    for (const filename of names) {
      const row = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "file-link";
      const icon = document.createElement("span");
      icon.className = "file-icon";
      icon.textContent = "↓";
      icon.setAttribute("aria-hidden", "true");
      const name = document.createElement("span");
      name.className = "file-name";
      name.textContent = filename;
      const action = document.createElement("span");
      action.className = "download-label";
      action.textContent = "Download ↗";
      button.append(icon, name, action);
      button.setAttribute("aria-label", `Download ${filename}`);
      button.addEventListener("click", () => downloadFile(button, className, week, filename));
      row.append(button);
      $("file-list").append(row);
    }
    $("file-count").textContent = String(names.length);
    status(names.length ? `${className} · Week ${week} · ${names.length} ${names.length === 1 ? "file" : "files"}` : "No files for this week yet.");
  } catch (error) {
    if (version === selectionVersion) status(errorMessage(error), true);
  } finally {
    if (version === selectionVersion) $("file-list").setAttribute("aria-busy", "false");
  }
}

$("browse-class").addEventListener("change", () => loadWeeks());
$("browse-week").addEventListener("change", loadFiles);
$("refresh-files").addEventListener("click", loadClasses);
loadClasses();
