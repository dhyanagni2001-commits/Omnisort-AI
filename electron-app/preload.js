// The only functions the page can reach.

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("omnisort", {
  async api(method, route, body) {
    const { data, error } = await ipcRenderer.invoke("api", method, route, body);
    if (error) throw new Error(error);
    return data;
  },
  backendState: () => ipcRenderer.invoke("backend-state"),
  chooseFolders: (multiple) => ipcRenderer.invoke("choose-folders", Boolean(multiple)),
  defaultFolder: () => ipcRenderer.invoke("default-folder"),
  openSortedFolder: () => ipcRenderer.invoke("open-sorted-folder"),
  reveal: (id) => ipcRenderer.invoke("reveal", Number(id)),
  openFile: async (id) => {
    const { error } = await ipcRenderer.invoke("open-file", Number(id));
    if (error) throw new Error(error);
  },
  copy: (text) => ipcRenderer.invoke("copy", text),
  saveRecoveryKey: (key) => ipcRenderer.invoke("save-recovery-key", key),
  icon: (target) => ipcRenderer.invoke("icon", target),
  loginItem: (enabled) => ipcRenderer.invoke("login-item", enabled),
  onBackendState: (handler) => ipcRenderer.on("backend-state", (event, state) => handler(state)),
  onShow: (handler) => ipcRenderer.on("show", (event, name) => handler(name)),
  onEvent: (handler) => ipcRenderer.on("event", (event, data) => handler(data)),
});
