// Desktop shell: window, menu bar item, and a narrow bridge between the page and the backend.

const { app, BrowserWindow, Menu, Notification, Tray, clipboard, dialog, ipcMain, nativeImage, powerMonitor, session, shell } = require("electron");
const fs = require("fs");
const path = require("path");
const { Backend } = require("./backend");

// Routes the page may call. Anything else is refused.
const ROUTES = [
  /^GET \/api\/(status|stats|files|folders|settings|preview|review|batches|metrics|reminders)$/,
  /^GET \/api\/(files|search)\?[\w=&%.~*'()+-]+$/,
  /^PUT \/api\/settings$/,
  /^POST \/api\/(pause|resume|undo|ask|model\/download|model\/cancel)$/,
  /^POST \/api\/preview\/(start|stop|apply)$/,
  /^POST \/api\/review\/(resolve|dismiss|retry)$/,
  /^POST \/api\/files\/\d+\/(folder|name|reminder|reminder\/remove)$/,
  /^POST \/api\/vault\/(begin|finish|unlock|lock|recover|off)$/,
];

let window = null;
let tray = null;
let quitting = false;
let paused = false;
let trayRefresh = null;
const backend = new Backend(app.isPackaged);

function send(channel, data) {
  if (window && !window.isDestroyed()) window.webContents.send(channel, data);
}

function showWindow() {
  if (window) {
    window.show();
    window.focus();
    return;
  }
  if (app.dock) app.dock.show();
  window = new BrowserWindow({
    width: 1000, height: 680, minWidth: 760, minHeight: 480,
    titleBarStyle: "hiddenInset",
    trafficLightPosition: { x: 18, y: 18 },
    // The sidebar shows the standard macOS material; the page paints the rest.
    vibrancy: "sidebar",
    backgroundColor: "#00000000",
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true, nodeIntegration: false, sandbox: true,
    },
  });
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", (event) => event.preventDefault());
  window.once("ready-to-show", () => window.show());
  // Closing frees the window's memory. Sorting continues from the menu bar.
  window.on("closed", () => {
    window = null;
    if (app.dock && !quitting) app.dock.hide();
  });
  window.loadFile(path.join(__dirname, "app.html"));
}

async function openSortedFolder() {
  try {
    const { output_folder: folder } = await backend.request("GET", "/api/status");
    const problem = await shell.openPath(folder);
    if (problem) dialog.showMessageBox({ message: "Nothing has been sorted yet.", detail: folder });
  } catch { /* The backend is still starting. */ }
}

async function refreshTray() {
  let label = backend.state === "failed" ? "OmniSort has stopped" : "Starting…";
  if (backend.state === "ready") {
    try {
      const status = await backend.request("GET", "/api/status");
      paused = status.paused;
      const waiting = status.review + status.waiting;
      label = !status.setup_complete ? "Finish setup to begin" : paused ? "Paused" : "Watching for new files";
      if (waiting) label += ` · ${waiting} need attention`;
    } catch { /* Keep the default label. */ }
  }
  tray.setContextMenu(Menu.buildFromTemplate([
    { label, enabled: false },
    { type: "separator" },
    { label: "Open OmniSort", click: showWindow },
    { label: "Open Sorted Folder", click: openSortedFolder },
    {
      label: paused ? "Resume Sorting" : "Pause Sorting",
      enabled: backend.state === "ready",
      click: () => backend.request("POST", paused ? "/api/resume" : "/api/pause").catch(() => {}),
    },
    { type: "separator" },
    { label: "Quit OmniSort", click: () => app.quit() },
  ]));
}

// Tell the user about dates that have come close. The backend reports each one once per stage.
async function checkDates() {
  if (backend.state !== "ready") return;
  try {
    const due = await backend.request("POST", "/api/reminders/check");
    if (!due.length) return;
    const when = ({ days }) => (days === 0 ? "today" : days === 1 ? "tomorrow" : `in ${days} days`);
    const verb = { expires: "expires", renews: "renews", "payment due": "must be paid" };
    const line = (d) => `${d.name} ${verb[d.kind]} ${when(d)}`;
    const notice = new Notification({
      title: due.length === 1 ? "A date is coming up" : `${due.length} dates are coming up`,
      body: due.slice(0, 3).map(line).join("\n"),
    });
    notice.on("click", () => { showWindow(); send("show", "dates"); });
    notice.show();
  } catch { /* Checked again within the hour. */ }
}

function scheduleTrayRefresh() {
  if (!trayRefresh) trayRefresh = setTimeout(() => { trayRefresh = null; refreshTray(); }, 500);
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", showWindow);

  app.whenReady().then(() => {
    session.defaultSession.setPermissionRequestHandler((contents, permission, callback) => callback(false));

    const icon = nativeImage.createFromPath(path.join(__dirname, "assets", "trayTemplate.png"));
    icon.setTemplateImage(true);
    tray = new Tray(icon);
    tray.setToolTip("OmniSort");

    ipcMain.handle("api", async (event, method, route, body) => {
      if (!ROUTES.some((allowed) => allowed.test(`${method} ${route}`))) return { error: "Not allowed" };
      try {
        return { data: await backend.request(method, route, body) };
      } catch (error) {
        return { error: error.message };
      }
    });
    ipcMain.handle("backend-state", () => backend.state);
    ipcMain.handle("choose-folders", async (event, multiple) => {
      const result = await dialog.showOpenDialog(window, {
        properties: ["openDirectory", "createDirectory", ...(multiple ? ["multiSelections"] : [])],
      });
      return result.canceled ? [] : result.filePaths;
    });
    ipcMain.handle("default-folder", () => app.getPath("downloads"));
    ipcMain.handle("open-sorted-folder", openSortedFolder);
    // Reveal by id, so the page cannot open arbitrary paths.
    ipcMain.handle("reveal", async (event, id) => {
      const files = await backend.request("GET", "/api/files?limit=500");
      const file = files.find((f) => f.id === id);
      if (file) shell.showItemInFolder(file.destination_path);
    });
    // Opens a file by id in its usual app. Encrypted files open as a temporary read-only copy.
    ipcMain.handle("open-file", async (event, id) => {
      try {
        const { path: target } = await backend.request("POST", `/api/files/${Number(id)}/open`);
        const problem = await shell.openPath(target);
        return { error: problem || undefined };
      } catch (error) {
        return { error: error.message };
      }
    });
    ipcMain.handle("copy", (event, text) => clipboard.writeText(String(text)));
    ipcMain.handle("save-recovery-key", async (event, key) => {
      const { canceled, filePath } = await dialog.showSaveDialog(window, {
        defaultPath: path.join(app.getPath("documents"), "OmniSort Recovery Key.txt"),
      });
      if (canceled) return false;
      fs.writeFileSync(filePath, `# OmniSort recovery key. Anyone with this key can read your encrypted files.\n`
        + `# It also works without OmniSort: age -d -i "OmniSort Recovery Key.txt" file.age > file\n${key}\n`, { mode: 0o600 });
      return true;
    });
    // Finder's own icons. The page can only ask for an icon, not read the file.
    ipcMain.handle("icon", async (event, target) => {
      try {
        return (await app.getFileIcon(String(target), { size: "normal" })).toDataURL();
      } catch {
        return null;
      }
    });
    ipcMain.handle("login-item", (event, enabled) => {
      if (typeof enabled === "boolean") app.setLoginItemSettings({ openAtLogin: enabled });
      return app.getLoginItemSettings().openAtLogin;
    });

    backend.on("state", (state) => {
      send("backend-state", state);
      scheduleTrayRefresh();
      if (state.state === "ready") checkDates();
    });
    setInterval(checkDates, 3600000);
    const lock = () => backend.request("POST", "/api/vault/lock").catch(() => {});
    powerMonitor.on("lock-screen", lock);
    powerMonitor.on("suspend", lock);
    backend.on("event", (event) => { send("event", event); scheduleTrayRefresh(); });
    backend.start();
    refreshTray();

    // Started at login: stay in the menu bar.
    if (app.getLoginItemSettings().wasOpenedAtLogin) app.dock?.hide();
    else showWindow();
  });

  app.on("activate", showWindow);
  app.on("window-all-closed", () => {});
  app.on("before-quit", (event) => {
    if (quitting) return;
    event.preventDefault();
    quitting = true;
    backend.stop().finally(() => app.quit());
  });
}
