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
  icon: (target) => ipcRenderer.invoke("icon", target),
  loginItem: (enabled) => ipcRenderer.invoke("login-item", enabled),
  onBackendState: (handler) => ipcRenderer.on("backend-state", (event, state) => handler(state)),
  onEvent: (handler) => ipcRenderer.on("event", (event, data) => handler(data)),
});
