// Page logic. All text from files is inserted with textContent, never as HTML.

const { api } = window.omnisort;
const $ = (id) => document.getElementById(id);

const SENSITIVE_LABELS = {
  payment_card: "Payment cards", pin_or_password: "PINs and passwords", passport: "Passports", visa: "Travel visas",
  ssn: "Social Security numbers", aadhaar: "Aadhaar", pan: "PAN", driving_licence: "Driving licences",
  national_id: "National ID cards", iban: "IBANs", secret_key: "Private keys and tokens", ai_flagged: "Other files the AI flags",
};

let status = null;
let view = { name: "recent" };   // recent, review, dates, settings, or { name: "folder", folder }
let setupStep = null;
let query = "";
let previewEdits = new Map();
let chosen = null;

// el("button.default", { onclick }, "Text", child) builds one element.
function el(spec, props = {}, ...children) {
  const [tag, ...classes] = spec.split(".");
  const node = document.createElement(tag);
  node.className = classes.join(" ");
  for (const [key, value] of Object.entries(props)) {
    if (key in node && key !== "list") node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false && c !== ""));
  return node;
}

let messageTimer;
function say(text) {
  $("message").textContent = text;
  $("message").hidden = false;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => { $("message").hidden = true; }, 5000);
}

// Runs an action from a control and shows any failure.
function act(work) {
  return async (event) => {
    const control = event?.currentTarget;
    if (control) control.disabled = true;
    try { await work(event); } catch (error) { say(error.message); } finally { if (control) control.disabled = false; }
  };
}

const shortPath = (path) => path.replace(/^\/Users\/[^/]+(?=\/|$)/, "~");
const count = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const utc = (text) => new Date(`${text.replace(" ", "T")}Z`);
const clock = (date) => date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
function day(date) {
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(date).setHours(0, 0, 0, 0)) / 86400000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return date.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });
}

// Finder icons, fetched once per file type or folder.
const icons = new Map();
function icon(path, key) {
  const image = el("img", { alt: "" });
  if (path) {
    if (!icons.has(key)) icons.set(key, window.omnisort.icon(path));
    icons.get(key).then((data) => { if (data) image.src = data; else icons.delete(key); });
  }
  return image;
}
const fileIcon = (path, encrypted) => {
  const name = encrypted ? path.replace(/\.age$/, "") : path;
  return icon(name, (name || "").split(".").pop().toLowerCase());
};
const folderIcon = () => icon(status.watch_folders[0] ? `${status.watch_folders[0]}/..` : "/Users/Shared", "/folder");

function folderInput(value, onchange, label, plain) {
  return el(plain ? "input.plain" : "input", {
    type: "text", value: value || "", list: "folderNames", maxLength: 40, placeholder: "Choose folder", "aria-label": label, onchange,
    onkeydown: (event) => { if (event.key === "Enter") event.currentTarget.blur(); },
  });
}

async function loadFolderNames() {
  const folders = await api("GET", "/api/folders");
  $("folderNames").replaceChildren(...folders.map((f) => el("option", { value: f.name })));
}

const nameCell = (name, detail, path) => el("td.name", { title: path || name }, el("b", {}, name), el("small", {}, detail || ""));

// A name that reads as text until it is pointed at. `was` is the old name when it has changed.
function editableName(name, was, detail, path, onchange) {
  const input = el("input.plain", { type: "text", value: name, maxLength: 255, spellcheck: false, "aria-label": `Name of ${name}`,
    onchange: (event) => onchange(event, input),
    onkeydown: (event) => { if (event.key === "Enter") event.currentTarget.blur(); } });
  return el("td.name", { title: path || name }, input, el("small", {}, [was !== name && `Was ${was}`, detail].filter(Boolean).join(" · ")));
}

// ── model ──────────────────────────────────────────────────────────────────

const download = () => act(() => api("POST", "/api/model/download"));
const cancel = () => act(() => api("POST", "/api/model/cancel"));

function modelStrip() {
  const m = status.model;
  if (m.state === "ready") return null;
  if (m.state === "downloading") {
    return el("div.strip", {}, el("span", {}, `Downloading AI model, ${m.percent}%`),
      el("progress", { max: 100, value: m.percent, "aria-label": "Model download" }), el("button", { onclick: cancel() }, "Cancel"));
  }
  if (m.state === "engine_missing") return el("div.strip", {}, el("span.warn", {}, "The AI engine is missing. Download OmniSort again."));
  return el("div.strip", {}, el(m.error ? "span.warn" : "span", {}, m.error || "Documents are waiting for the AI model."),
    el("button", { onclick: download() }, m.error ? "Try Again" : `Download (${m.size_gb} GB)`));
}

// ── first run ──────────────────────────────────────────────────────────────

async function renderSetup() {
  if (chosen === null) chosen = status.watch_folders.length ? status.watch_folders : [await window.omnisort.defaultFolder()];
  setupStep ||= "folders";
  await { folders: setupFolders, model: setupModel, preview: setupPreview }[setupStep]();
}

const sheet = (...children) => $("setup").replaceChildren(el("div.drag-only"), el("div.sheet", {}, ...children));

async function startPreview() {
  previewEdits = new Map();
  await api("POST", "/api/preview/start");
  setupStep = "preview";
  await setupPreview();
}

function setupFolders() {
  sheet(
    el("h1", {}, "Which folders should OmniSort tidy?"),
    el("p", {}, "You’ll see where each file would go before anything is moved."),
    el("ul.box", {}, chosen.map((folder) => el("li", {}, icon(folder, folder), el("span.text", {}, shortPath(folder)),
      el("button.quiet", { "aria-label": `Remove ${folder}`, onclick: () => { chosen = chosen.filter((f) => f !== folder); setupFolders(); } }, "Remove"))),
      !chosen.length && el("li", {}, el("span.note", {}, "No folders chosen"))),
    el("p.note", {}, `Sorted files go to ${shortPath(status.output_folder)}.`),
    el("div.buttons", {},
      el("button", { onclick: act(async () => { chosen = [...new Set([...chosen, ...await window.omnisort.chooseFolders(true)])]; setupFolders(); }) }, "Add Folder…"),
      el("span.gap"),
      el("button.default", { disabled: !chosen.length, onclick: act(async () => {
        await api("PUT", "/api/settings", { watch_folders: chosen });
        await refreshStatus();
        if (status.model.state === "ready") return startPreview();
        setupStep = "model";
        await setupModel();
      }) }, "Continue")));
}

async function setupModel() {
  const m = status.model;
  if (m.state === "ready") return startPreview();
  const busy = m.state === "downloading";
  sheet(
    el("h1", {}, busy ? "Downloading the AI model" : "OmniSort needs an AI model"),
    el("p", {}, busy ? `${m.percent}% of ${m.size_gb} GB. You can leave this window open and carry on.`
      : `It reads your files on this Mac and picks the folders. Nothing is uploaded. The download is ${m.size_gb} GB and happens once.`),
    busy && el("progress", { max: 100, value: m.percent, "aria-label": "Model download" }),
    m.error && el("p.warn", {}, m.error),
    el("div.buttons", {},
      el("button", { onclick: () => { setupStep = "folders"; setupFolders(); } }, "Back"),
      el("button.quiet", { title: "Only photos, media and sensitive files are sorted without the model.", onclick: act(startPreview) }, "Continue Without It"),
      el("span.gap"),
      busy ? el("button", { onclick: cancel() }, "Cancel") : el("button.default", { onclick: download() }, m.error ? "Try Again" : "Download")));
}

async function setupPreview() {
  const preview = await api("GET", "/api/preview");
  if (preview.active) {
    sheet(el("h1", {}, "Reading your files"),
      el("progress", { max: preview.total || 1, value: preview.done, "aria-label": "Files read" }),
      el("p", {}, `${preview.done} of ${preview.total}. Nothing is being moved.`),
      el("div.buttons", {}, el("span.gap"), el("button", { onclick: act(() => api("POST", "/api/preview/stop")) }, "Stop Here")));
    return;
  }
  await loadFolderNames();
  const groups = new Map();
  for (const item of preview.items) {
    const edit = previewEdits.get(item.path) || { include: Boolean(item.folder) && item.state === "ready", folder: item.folder || "", name: item.new_name || item.filename };
    previewEdits.set(item.path, edit);
    const key = item.state === "ready" ? item.folder : item.state === "waiting_ai" ? "Waiting for the AI model" : "You decide";
    groups.set(key, [...(groups.get(key) || []), { item, edit }]);
  }
  // Files that need a choice come first, files that cannot be sorted yet come last.
  const order = { review: 0, ready: 1, waiting_ai: 2 };
  const sorted = [...groups].sort(([, a], [, b]) => order[a[0].item.state] - order[b[0].item.state]);
  const go = el("button.default", { onclick: act(async () => {
    const items = preview.items.map((i) => ({ path: i.path, edit: previewEdits.get(i.path), state: i.state, suggested: i.new_name || i.filename }))
      .filter(({ edit, state }) => (edit.include && edit.folder.trim()) || state === "waiting_ai")
      .map(({ path, edit, suggested }) => ({ path, folder: edit.include && edit.folder.trim() ? edit.folder.trim() : null,
        name: edit.name === suggested ? null : edit.name }));
    const result = await api("POST", "/api/preview/apply", { items });
    previewEdits = new Map();
    setupStep = null;
    if (result.failed.length) say(`${count(result.failed.length, "file")} could not be moved.`);
    view = { name: "recent" };
    await route();
  }) });
  const update = () => {
    const n = [...previewEdits.values()].filter((e) => e.include && e.folder.trim()).length;
    go.textContent = n ? `Move ${count(n, "File")}` : "Start Without Moving";
  };
  update();
  const row = ({ item, edit }) => {
    const line = el(edit.include ? "tr" : "tr.off");
    const set = (include) => { edit.include = include; box.checked = include; line.className = include ? "" : "off"; update(); };
    const box = el("input", { type: "checkbox", checked: edit.include, "aria-label": `Move ${item.filename}`, onchange: () => set(box.checked) });
    const folder = folderInput(edit.folder, () => { edit.folder = folder.value; set(Boolean(folder.value.trim())); }, `Folder for ${item.filename}`, true);
    line.append(el("td.check", {}, box), el("td.icon", {}, fileIcon(item.path)), item.state === "ready"
      ? editableName(edit.name, item.filename, item.reason, item.path, (_, input) => { edit.name = input.value = input.value.trim() || item.filename; })
      : nameCell(item.filename, item.state === "waiting_ai" ? "" : item.reason, item.path), el("td.where", {}, folder));
    return line;
  };
  $("setup").replaceChildren(
    el("div.dragbar", {}, el("h1", {}, preview.items.length ? `Where ${count(preview.items.length, "file")} would go` : "Nothing to sort yet")),
    el("div.preview", {}, preview.items.length
      ? sorted.map(([name, rows]) => el("table.files", {}, el("caption", {}, rows[0].item.state === "ready" && folderIcon(), name), el("tbody", {}, rows.map(row))))
      : el("p.nothing", {}, "New files will be sorted when they arrive.")),
    el("div.actions", {},
      status.setup_complete
        ? el("button", { onclick: act(async () => { setupStep = null; previewEdits = new Map(); await route(); }) }, "Cancel")
        : el("button", { onclick: () => { setupStep = "folders"; setupFolders(); } }, "Back"),
      el("button", { onclick: act(startPreview) }, "Read Again"),
      el("span.gap"), go));
}

// ── main window ────────────────────────────────────────────────────────────

function renderSidebar(stats) {
  const item = (target, label, n, image) => {
    const current = view.name === target.name && view.folder === target.folder;
    return el("button", { ...(current ? { "aria-current": "page" } : {}), onclick: act(async () => { view = target; query = ""; await route(); $("view").focus(); }) },
      image, el("span.label", {}, label), n ? el("span.n", {}, n.toLocaleString()) : null);
  };
  const names = Object.entries(stats.by_category);
  const fixed = ["Sensitive", "Duplicates"];
  const topics = names.filter(([n]) => !fixed.includes(n)).sort(([a], [b]) => a.localeCompare(b));
  $("sidebar").replaceChildren(
    item({ name: "recent" }, "Recent"), item({ name: "review" }, "Needs Review", status.review + status.waiting), item({ name: "dates" }, "Dates"), item({ name: "settings" }, "Settings"),
    names.length ? el("h2", {}, "Folders") : "",
    ...topics.map(([name, n]) => item({ name: "folder", folder: name }, name, n, folderIcon())),
    ...fixed.filter((n) => stats.by_category[n]).map((name) => item({ name: "folder", folder: name }, name, stats.by_category[name], folderIcon())));
}

// Encrypted files need the key. macOS asks for Touch ID or the Mac password.
async function unlocked(needed, work) {
  if (needed && !status.vault.unlocked) {
    await api("POST", "/api/vault/unlock");
    await refreshStatus();
  }
  return work();
}

async function undo(body) {
  const result = await api("POST", "/api/undo", body);
  say(result.failed.length ? `${result.failed[0].filename}: ${result.failed[0].error}` : `${count(result.restored, "file")} put back.`);
  await route();
}

function fileRow(file) {
  const undone = file.status === "undone";
  const folder = folderInput(file.category, act(async () => {
    const name = folder.value.trim();
    if (!name || name === file.category) { folder.value = file.category; return; }
    try {
      await unlocked(file.encrypted, () => api("POST", `/api/files/${file.id}/folder`, { folder: name }));
    } finally {
      await route();
    }
  }), `Folder for ${file.filename}`, true);
  const was = file.original_path.split("/").pop();
  const rename = act(async (event) => {
    const name = event.currentTarget.value.trim();
    if (name && name !== file.filename) await api("POST", `/api/files/${file.id}/name`, { name });
    await route();
  });
  return el(undone ? "tr.off" : "tr", {},
    el("td.icon", {}, fileIcon(file.destination_path, file.encrypted)),
    undone ? nameCell(file.filename, file.reason, file.destination_path) : editableName(file.filename, was, [file.encrypted && "Encrypted", file.reason].filter(Boolean).join(" · "), file.destination_path, rename),
    el("td.where", {}, undone ? "Put back" : folder),
    el("td.do", {}, !undone && [
      el("button.quiet", { onclick: act(() => unlocked(file.encrypted, () => window.omnisort.openFile(file.id))) }, "Open"),
      el("button.quiet", { onclick: act(() => window.omnisort.reveal(file.id)) }, "Reveal"),
      el("button.quiet", { onclick: act(() => unlocked(file.encrypted, () => undo({ file_ids: [file.id] }))) }, "Undo")]),
    el("td.time", {}, clock(utc(file.processed_at))));
}

// The answer to a question, above the matching files.
let answer = null;      // { question, busy, result, error }
const isQuestion = (text) => /\?\s*$/.test(text) || /^(who|what|when|where|which|why|how|is|are|do|does|did|can)\b.+\s.+\s/i.test(text);

async function ask(question) {
  const mine = answer = { question, busy: true };
  await route();
  try { mine.result = await api("POST", "/api/ask", { question }); } catch (error) { mine.error = error.message; }
  mine.busy = false;
  if (answer === mine && query === question) await route();
}

function answerPanel() {
  if (answer?.question !== query) {
    return el("div.answer", {}, el("button", { onclick: act(() => ask(query)) }, "Answer From My Files"));
  }
  if (answer.busy) return el("div.answer", { role: "status" }, el("p.second", {}, "Reading your files…"));
  if (answer.error) return el("div.answer", { role: "status" }, el("p.warn", {}, answer.error));
  const { answer: text, quote, file } = answer.result;
  if (!text) return el("div.answer", { role: "status" }, el("p", {}, "Your files do not seem to say."), el("p.second", {}, "Sensitive files are not searched."));
  return el("div.answer", { role: "status" }, el("p.big", {}, text),
    quote !== text && el("p.second", {}, `“${quote}”`),
    file && el("p.from", {}, fileIcon(file.destination_path), el("span", {}, file.filename),
      el("button.quiet", { onclick: act(() => window.omnisort.openFile(file.id)) }, "Open"),
      el("button.quiet", { onclick: act(() => window.omnisort.reveal(file.id)) }, "Reveal")));
}

async function renderFiles() {
  const inFolder = view.name === "folder" ? `&folder=${encodeURIComponent(view.folder)}` : "";
  const [files, batches] = await Promise.all([
    query ? api("GET", `/api/search?q=${encodeURIComponent(query)}&limit=30`) : api("GET", `/api/files?limit=200${inFolder}`),
    api("GET", "/api/batches"), loadFolderNames()]);
  const search = el("input", { type: "search", value: query, placeholder: "Search or ask a question", title: "For example: When does my car insurance end?", "aria-label": "Search sorted files or ask a question",
    onchange: () => { query = search.value.trim(); if (query) view = { name: "recent" };
      (query && isQuestion(query) && status.answer_questions ? ask(query) : route()).catch((e) => say(e.message)); } });
  const batch = view.name === "recent" && !query && batches[0];
  const { enabled, unlocked: open } = status.vault;
  $("tools").replaceChildren(
    batch ? el("button", { onclick: act(() => unlocked(enabled, () => undo({ batch_id: batch.batch_id }))) }, `Undo First Sort (${batch.count})`) : "",
    view.folder === "Sensitive" && enabled ? el("button", { onclick: act(async () => { await api("POST", `/api/vault/${open ? "lock" : "unlock"}`); await route(); }) }, open ? "Lock" : "Unlock…") : "",
    view.folder === "Sensitive" && !enabled && status.vault.available ? el("button", { onclick: act(encryptionDialog) }, "Encrypt…") : "",
    view.name === "folder" ? el("button", { onclick: () => window.omnisort.openSortedFolder() }, "Open in Finder") : "", search);
  const groups = new Map();
  for (const file of files) {
    const key = query ? "Best matches" : day(utc(file.processed_at));
    groups.set(key, [...(groups.get(key) || []), file]);
  }
  $("view").replaceChildren(modelStrip() || "", query && status.answer_questions ? answerPanel() : "", ...(files.length
    ? [...groups].map(([name, rows]) => el("table.files", {}, el("caption", {}, name), el("tbody", {}, rows.map(fileRow))))
    : [el("p.nothing", {}, query ? `Nothing matches “${query}”.` : "Sorted files will be listed here.")]));
}

const KINDS = ["expires", "renews", "payment due"];
const localDay = (text) => new Date(`${text}T12:00`);

async function renderDates() {
  const items = await api("GET", "/api/reminders");
  $("tools").replaceChildren();
  const now = new Date();
  const row = (item) => {
    const save = act(async () => {
      if (when.value) await api("POST", `/api/files/${item.id}/reminder`, { kind: kind.value, date: when.value });
      await route();
    });
    const kind = el("select", { "aria-label": `What happens to ${item.filename}`, onchange: save }, KINDS.map((k) => el("option", { value: k, selected: k === item.kind }, k[0].toUpperCase() + k.slice(1))));
    const when = el("input", { type: "date", value: item.date, required: true, "aria-label": `Date for ${item.filename}`, onchange: save });
    const days = Math.round((localDay(item.date) - new Date(now).setHours(12, 0, 0, 0)) / 86400000);
    const left = days < 0 ? `${count(-days, "day")} ago` : days === 0 ? "Today" : days < 60 ? `In ${count(days, "day")}` : `In ${count(Math.round(days / 30.4), "month")}`;
    return el("tr", {}, el("td.icon", {}, fileIcon(item.destination_path, item.encrypted)), nameCell(item.filename, `${left} · ${item.category}`, item.destination_path),
      el("td.when", {}, kind, when),
      el("td.do", {}, el("button.quiet", { onclick: act(() => unlocked(item.encrypted, () => window.omnisort.openFile(item.id))) }, "Open"),
        el("button.quiet", { onclick: act(async () => { await api("POST", `/api/files/${item.id}/reminder/remove`); await route(); }) }, "Remove")));
  };
  const today = [now.getFullYear(), String(now.getMonth() + 1).padStart(2, "0"), String(now.getDate()).padStart(2, "0")].join("-");
  const table = (name, rows) => (rows.length ? el("table.files", {}, el("caption", {}, name), el("tbody", {}, rows.map(row))) : "");
  $("view").replaceChildren(modelStrip() || "", table("Coming up", items.filter((i) => i.date >= today)), table("Past", items.filter((i) => i.date < today).reverse()),
    items.length ? el("p.note.inset", {}, "Read from your files by AI. Check important dates yourself.")
      : el("p.nothing", {}, "When a file says when it expires, renews or must be paid, the date is listed here."));
}

// ── encryption ─────────────────────────────────────────────────────────────

async function encryptionDialog() {
  const { recovery_key: key } = await api("POST", "/api/vault/begin");
  const dialog = el("dialog");
  const last = el("input", { type: "text", maxLength: 6, size: 8, spellcheck: false, autocomplete: "off", "aria-label": "Last 6 characters of the recovery key", oninput: () => { on.disabled = last.value.trim().length !== 6; } });
  const problem = el("p.warn", { role: "alert" });
  const on = el("button.default", { disabled: true, onclick: async () => {
    on.disabled = true;
    problem.textContent = "";
    try {
      await api("POST", "/api/vault/finish", { value: last.value });
      dialog.close();
      say("Your Sensitive folder is being encrypted.");
      await route();
    } catch (error) { problem.textContent = error.message; on.disabled = false; }
  } }, "Encrypt");
  dialog.append(
    el("h1", {}, "Save your recovery key first"),
    el("p", {}, "Files in Sensitive will open only after Touch ID or your Mac password. If this Mac is lost or erased, this key is the only way to read them. OmniSort cannot recover it for you."),
    el("code", {}, key),
    el("div.buttons", {}, el("button", { onclick: act(async () => { if (await window.omnisort.saveRecoveryKey(key)) say("Recovery key saved."); }) }, "Save…"),
      el("button", { onclick: act(async () => { await window.omnisort.copy(key); say("Recovery key copied."); }) }, "Copy")),
    el("p", {}, "Keep it somewhere other than this Mac, such as a password manager or on paper."),
    el("label", {}, "Type its last 6 characters to show you have it ", last), problem,
    el("div.buttons", {}, el("span.gap"), el("button", { onclick: () => dialog.close() }, "Cancel"), on));
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
}

function vaultSettings() {
  const { available, enabled } = status.vault;
  if (!available && !enabled) return el("div.box", {}, el("div", {}, el("span.text", {}, "Encryption needs a Mac with a Secure Enclave.")));
  if (!enabled) return el("div.box", {}, el("div", {}, el("span.text", {}, "Encrypt with Touch ID"), el("button", { onclick: act(encryptionDialog) }, "Turn On…")));
  const key = el("input", { type: "text", placeholder: "Recovery key, if Touch ID does not work", spellcheck: false, autocomplete: "off", "aria-label": "Recovery key" });
  return el("div.box", {},
    el("div", {}, el("span.text", {}, "Encrypted"), el("button", { onclick: act(async () => {
      await api("POST", "/api/vault/off");
      say("Your Sensitive folder is no longer encrypted.");
      await route();
    }) }, "Turn Off")),
    el("div", {}, key, el("button", { onclick: act(async () => { await api("POST", "/api/vault/recover", { value: key.value }); say("Touch ID works again on this Mac."); await route(); }) }, "Use Key")));
}

async function renderReview() {
  const [items] = await Promise.all([api("GET", "/api/review"), loadFolderNames()]);
  $("tools").replaceChildren(items.length ? el("button", { onclick: act(async () => { await api("POST", "/api/review/retry"); say("Reading these files again."); }) }, "Try Again") : "");
  const row = (item) => {
    const folder = folderInput(item.folder, null, `Folder for ${item.filename}`);
    return el("tr", {}, el("td.icon", {}, fileIcon(item.path)), nameCell(item.filename, item.state === "waiting_ai" ? "" : item.reason, item.path), el("td.where", {}, folder),
      el("td.do.wide", {},
        el("button.quiet", { onclick: act(async () => { await api("POST", "/api/review/dismiss", { path: item.path }); await route(); }) }, "Leave"), " ",
        el("button", { onclick: act(async () => { await api("POST", "/api/review/resolve", { path: item.path, folder: folder.value }); await route(); }) }, "Move")));
  };
  const group = (name, state) => {
    const rows = items.filter((i) => i.state === state);
    return rows.length ? el("table.files", {}, el("caption", {}, name), el("tbody", {}, rows.map(row))) : "";
  };
  $("view").replaceChildren(modelStrip() || "", group("Not moved, because OmniSort was unsure", "review"), group("Waiting for the AI model", "waiting_ai"),
    items.length ? "" : el("p.nothing", {}, "No files need a decision."));
}

async function renderSettings() {
  const [settings, atLogin] = await Promise.all([api("GET", "/api/settings"), window.omnisort.loginItem()]);
  const save = async (changes) => { await api("PUT", "/api/settings", changes); await refreshStatus(); await renderSettings(); };
  const instruction = el("input", { type: "text", maxLength: 300, placeholder: "Put machine learning slides in ML Slides", "aria-label": "New instruction",
    onkeydown: (event) => { if (event.key === "Enter") add(); } });
  const add = act(async () => { if (instruction.value.trim()) await save({ instructions: [...settings.instructions, instruction.value.trim()] }); });
  const model = el("select", { "aria-label": "AI model", onchange: act(() => save({ model: model.value })) },
    [["auto", "Automatic"], ["qwen3.5:4b-q4_K_M", "Qwen 3.5 4B, 3.3 GB"], ["qwen3.5:2b-q4_K_M", "Qwen 3.5 2B, 1.9 GB"]]
      .map(([value, label]) => el("option", { value, selected: value === settings.model }, label)));
  const login = el("input", { type: "checkbox", checked: atLogin, onchange: act(() => window.omnisort.loginItem(login.checked)) });
  const naming = el("input", { type: "checkbox", checked: settings.rename_unclear, onchange: act(() => save({ rename_unclear: naming.checked })) });
  const toggle = (name, label, title) => {
    const box = el("input", { type: "checkbox", checked: settings[name], onchange: act(() => save({ [name]: box.checked })) });
    return el("label", { title }, el("span.text", {}, label), box);
  };
  const on = new Set(settings.sensitive_route_types);

  $("tools").replaceChildren();
  $("view").replaceChildren(modelStrip() || "", el("div.settings", {},
    el("h2", {}, "Watched folders"),
    el("ul.box", {}, settings.watch_folders.map((folder) => el("li", {}, icon(folder, folder), el("span.text", {}, shortPath(folder)),
      el("button.quiet", { "aria-label": `Stop watching ${folder}`, onclick: act(() => save({ watch_folders: settings.watch_folders.filter((f) => f !== folder) })) }, "Remove")))),
    el("div.buttons", {},
      el("button", { onclick: act(async () => {
        const folders = await window.omnisort.chooseFolders(true);
        if (folders.length) await save({ watch_folders: [...new Set([...settings.watch_folders, ...folders])] });
      }) }, "Add Folder…"),
      el("button", { onclick: act(async () => { await startPreview(); await route(); }) }, "Sort Files Already There…")),
    el("p.note", {}, "Files already in a folder stay put unless you ask. New ones are sorted."),
    el("h2", {}, "Sorted files"),
    el("div.box", {}, el("div", {}, folderIcon(), el("span.text", {}, shortPath(settings.output_folder)),
      el("button", { onclick: act(async () => { const [folder] = await window.omnisort.chooseFolders(false); if (folder) await save({ output_folder: folder }); }) }, "Change…"))),
    el("h2", {}, "Your instructions"),
    el("ul.box", {}, settings.instructions.map((text, index) => el("li", {}, el("span.text", {}, text),
      el("button.quiet", { "aria-label": `Remove instruction: ${text}`, onclick: act(() => save({ instructions: settings.instructions.filter((_, i) => i !== index) })) }, "Remove"))),
      el("li", {}, instruction, el("button", { onclick: add }, "Add"))),
    el("h2", {}, "Goes in the Sensitive folder"),
    el("div.box.two", {}, Object.entries(SENSITIVE_LABELS).map(([type, label]) => {
      const box = el("input", { type: "checkbox", checked: on.has(type), onchange: act(() => {
        if (box.checked) on.add(type); else on.delete(type);
        return save({ sensitive_route_types: [...on] });
      }) });
      return el("label", {}, box, label);
    })),
    vaultSettings(),
    el("h2", {}, "General"),
    el("div.box", {}, el("div", {}, el("span.text", {}, "AI model"), model),
      el("label", { title: "For example, scan_0042.pdf. Sensitive files keep their names." }, el("span.text", {}, "Rename files with unclear names"), naming),
      toggle("answer_questions", "Answer questions from my files", "Keeps the text of sorted files on this Mac. Sensitive files are left out. Turning this off deletes the text."),
      toggle("reminders", "Remind me before things expire or must be paid", "Dates are read from new files as they are sorted."),
      el("label", {}, el("span.text", {}, "Open at login"), login))));
}

// ── shell ──────────────────────────────────────────────────────────────────

async function refreshStatus() {
  status = await api("GET", "/api/status");
  $("pauseButton").textContent = status.paused ? "Resume" : "Pause";
}

async function route() {
  const [stats] = await Promise.all([api("GET", "/api/stats"), refreshStatus()]);
  const setup = !status.setup_complete || setupStep === "preview";
  $("loading").hidden = true;
  $("setup").hidden = !setup;
  $("app").hidden = setup;
  if (setup) return renderSetup();
  if (view.name === "folder" && !stats.by_category[view.folder]) view = { name: "recent" };
  renderSidebar(stats);
  $("title").textContent = query ? "Search" : { recent: "Recent", review: "Needs Review", dates: "Dates", settings: "Settings", folder: view.folder }[view.name];
  $("statusText").textContent = `${count(stats.total, "file")} sorted${status.paused ? ", paused" : status.watching ? "" : ", not watching"}`;
  await { recent: renderFiles, folder: renderFiles, review: renderReview, dates: renderDates, settings: renderSettings }[view.name]();
}

// Do not redraw under someone who is typing.
const typing = () => document.activeElement?.matches("input[type=text], input[type=search], input[type=date], select");

let refreshTimer = null;
let refreshAgain = false;
function refresh() {
  if (refreshTimer) { refreshAgain = true; return; }
  refreshTimer = setTimeout(async () => {
    try {
      const before = status?.model.state;
      await refreshStatus();
      const reviewing = setupStep === "preview" && previewEdits.size;
      const choosing = setupStep === "folders" && !status.setup_complete;
      const modelMoved = before !== status.model.state || status.model.state === "downloading";
      if (!typing() && !reviewing && !choosing && (view.name !== "settings" || modelMoved)) await route();
    } catch { /* The backend is restarting; its state event redraws the page. */ }
    refreshTimer = null;
    if (refreshAgain) { refreshAgain = false; refresh(); }
  }, 300);
}

function onState({ state, detail }) {
  if (state === "ready") return route().catch((error) => say(error.message));
  $("app").hidden = $("setup").hidden = true;
  $("loading").hidden = false;
  $("loading").textContent = state === "failed" ? `OmniSort could not start. ${detail || ""}` : "Starting…";
}

$("pauseButton").onclick = act(async () => { await api("POST", status.paused ? "/api/resume" : "/api/pause"); await route(); });
window.omnisort.onEvent((event) => {
  if (event.type === "error") say(`${event.filename}: ${event.error}`);
  refresh();
});
window.omnisort.onShow((name) => { view = { name }; query = ""; if (status) route().catch((error) => say(error.message)); });
window.omnisort.onBackendState(onState);
window.omnisort.backendState().then((state) => onState({ state }));
