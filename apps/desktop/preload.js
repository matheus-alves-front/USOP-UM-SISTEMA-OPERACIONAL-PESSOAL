const { contextBridge } = require("electron");

contextBridge.exposeInMainWorld("jarvisDesktop", {
  version: "0.1.0"
});

