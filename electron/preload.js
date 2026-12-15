const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronAPI', {
  minimize: () => ipcRenderer.send('window-minimize'),
  maximize: () => ipcRenderer.send('window-maximize'),
  close: () => ipcRenderer.send('window-close'),
  // 文件夹选择
  selectFolder: (type) => ipcRenderer.invoke('select-folder', type),
  pickUploadSources: () => ipcRenderer.invoke('pick-upload-sources'),
  // 读取目录文件列表
  readDirectory: (path, options) => ipcRenderer.invoke('read-directory', path, options),
  // 打开文件
  openFile: (filePath) => ipcRenderer.invoke('open-file', filePath),
  openUploadedFile: (storedName) => ipcRenderer.invoke('open-uploaded-file', storedName),
  openExternal: (url) => ipcRenderer.invoke('open-external', url),
  saveFileAs: (sourcePath, defaultFileName) =>
    ipcRenderer.invoke('save-file-as', { sourcePath, defaultFileName }),
  saveUploadedFileAs: (storedName, defaultFileName) =>
    ipcRenderer.invoke('save-uploaded-file-as', { storedName, defaultFileName }),
  getFileSize: (filePath) => ipcRenderer.invoke('get-file-size', filePath),
  // 保存网络图片到本地
  saveMediaFromUrl: (url, defaultFileName, sourcePath) =>
    ipcRenderer.invoke('save-media-from-url', { url, defaultFileName, sourcePath }),
  // 开始拖拽文件（用于外部拖拽）
  startDrag: (filePath) => ipcRenderer.send('start-drag', filePath),
  // 移动文件到目标文件夹
  moveFile: (sourcePath, targetDir) => ipcRenderer.invoke('move-file', { sourcePath, targetDir }),
  fetchVllmModels: (vllmUrl) => ipcRenderer.invoke('fetch-vllm-models', vllmUrl),
  getAppVersion: () => ipcRenderer.invoke('get-app-version'),
  // 保存设置
  saveSettings: (settings) => ipcRenderer.invoke('save-settings', settings),
  // 加载设置
  loadSettings: () => ipcRenderer.invoke('load-settings'),
  // 保存应用状态
  saveAppState: (namespace, state) => ipcRenderer.invoke('save-app-state', { namespace, state }),
  // 加载应用状态
  loadAppState: (namespace) => ipcRenderer.invoke('load-app-state', namespace),
  // 监听后端服务状态
  onBackendStatus: (callback) => {
    const channel = 'backend-status';
    const subscription = (event, data) => callback(data);
    ipcRenderer.on(channel, subscription);
    return () => ipcRenderer.removeListener(channel, subscription);
  },
});
