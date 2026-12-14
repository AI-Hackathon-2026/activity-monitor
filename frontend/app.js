const $ = (id) => document.getElementById(id);
let maxFileBytes = 20 * 1024 * 1024;
let pendingUpload = null;

function showStatus(message, error = false) {
  $("status").textContent = message;
  $("status").className = error ? "error" : "";
}

async function api(path, options = {}) {
  const response = await fetch(`/api${path}`, options);
  const body = await response.json();
  if (!response.ok) {
    const message = typeof body.detail === "string" ? body.detail : "Please check the form values.";
    throw new Error(message);
  }
  return body;
}

function selection() {
  if (!$("filter-form").reportValidity()) return null;
  const className = $("class-name").value.trim();
  if (!className) throw new Error("Enter a class name.");
  return { class_name: className, week: Number($("week").value) };
}

function renderFiles(items, target, isAssignment) {
  const list = $(target);
  list.replaceChildren();
  for (const file of items.filter((item) => item.is_assignment === isAssignment)) {
    const row = document.createElement("li");
    const description = document.createElement("div");
    const name = document.createElement("strong");
    name.textContent = file.filename;
    const details = document.createElement("small");
    const author = file.is_assignment ? "Teacher" : file.student_name;
    details.textContent = `${author} · ${Math.ceil(file.size / 1024)} KB · ${new Date(file.created_at).toLocaleString()}`;
    description.append(name, details);
    const link = document.createElement("a");
    link.href = `/api/files/${encodeURIComponent(file._id)}/download`;
    link.textContent = "Download";
    row.append(description, link);
    list.append(row);
  }
  if (!list.children.length) {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.textContent = isAssignment ? "No assignments yet." : "No submissions yet.";
    list.append(empty);
  }
}

async function loadFiles() {
  const selected = selection();
  if (!selected) return;
  const items = await api(`/files?${new URLSearchParams(selected)}`);
  $("selection").textContent = `— ${selected.class_name}, week ${selected.week}`;
  renderFiles(items, "assignments", true);
  renderFiles(items, "submissions", false);
}

$("is-assignment").addEventListener("change", () => {
  const assignment = $("is-assignment").checked;
  $("student-field").hidden = assignment;
  $("student-name").required = !assignment;
});

$("filter-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  showStatus("Loading files…");
  try {
    await loadFiles();
    showStatus("");
  } catch (error) {
    showStatus(error.message, true);
  }
});

$("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("upload-button").disabled = true;
  try {
    if (!pendingUpload) {
      const selected = selection();
      if (!selected) return;
      const file = $("file").files[0];
      if (!file || file.size === 0 || file.size > maxFileBytes) {
        throw new Error(`Choose a nonempty file up to ${maxFileBytes / 1024 / 1024} MB.`);
      }
      showStatus("Uploading file…");
      const upload = await api("/uploads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...selected,
          is_assignment: $("is-assignment").checked,
          student_name: $("student-name").value,
          filename: file.name,
          size: file.size,
        }),
      });
      const response = await fetch(upload.upload_url, { method: "PUT", body: file });
      if (!response.ok) throw new Error("File upload failed. Please try again.");
      pendingUpload = upload.id;
    }
    showStatus("Finalizing upload…");
    await api(`/uploads/${pendingUpload}/complete`, { method: "POST" });
    pendingUpload = null;
    $("file").value = "";
    await loadFiles();
    showStatus("File uploaded.");
  } catch (error) {
    showStatus(pendingUpload ? `${error.message} Click Retry to finish this upload.` : error.message, true);
  } finally {
    $("upload-button").disabled = false;
    $("upload-button").textContent = pendingUpload ? "Retry finalization" : "Upload file";
  }
});

api("/config").then((config) => {
  maxFileBytes = config.max_file_bytes;
  $("file-limit").textContent = `Maximum file size: ${maxFileBytes / 1024 / 1024} MB.`;
}).catch((error) => showStatus(error.message, true));
