const { app, BrowserWindow, ipcMain, dialog, shell, nativeImage } = require('electron');
const path = require('path');
const fs = require('fs');
const { spawn } = require('child_process');
const http = require('http');
const https = require('https');
const { loadReleaseManifest } = require('./release-config');

const RELEASE_MANIFEST = loadReleaseManifest();
const RELEASE_RUNTIME = RELEASE_MANIFEST.runtime;

const APP_ICON_PATH = path.join(__dirname, '../public/logo.png');
const WINDOWS_APP_ID = 'com.worksurface.app';
const RENDERER_DEV_URL = 'http://127.0.0.1:3000';
const RENDERER_INDEX_PATH = path.join(__dirname, '../out/index.html');
const BACKEND_HOST = RELEASE_RUNTIME.backendHost;
const BACKEND_PORT = RELEASE_RUNTIME.backendPort;
const BACKEND_DIR = path.join(__dirname, '../backend');
const PACKAGED_BACKEND_EXE = path.join(process.resourcesPath, 'backend', 'WorkSurfaceBackend.exe');
const PACKAGED_BACKEND_RESOURCES_DIR = path.join(process.resourcesPath, 'backend-resources');
const PACKAGED_BACKEND_DATA_DIR = path.join(app.getPath('userData'), 'backend');
// 配置文件路径（存储在用户数据目录）
const CONFIG_PATH = path.join(app.getPath('userData'), 'settings.json');
const APP_STATE_PATH = path.join(app.getPath('userData'), 'app-state.json');
const IS_DEV =
  !app.isPackaged ||
  Boolean(process.defaultApp) ||
  /node_modules[\\/]+electron/i.test(process.execPath) ||
  process.env.NODE_ENV === 'development';

function getBackendUploadsDir() {
  const dataRoot = IS_DEV ? BACKEND_DIR : PACKAGED_BACKEND_DATA_DIR;
  return path.join(dataRoot, 'uploads');
}

function resolveUploadedFilePathFromUrl(urlString) {
  try {
    const parsed = new URL(urlString);
    if (parsed.pathname.startsWith('/uploads/')) {
      const storedName = decodeURIComponent(parsed.pathname.slice('/uploads/'.length)).trim();
      if (storedName) {
        return path.join(getBackendUploadsDir(), storedName);
      }
    }
  } catch (error) {
    console.warn('[Main] 解析上传文件 URL 失败:', error);
  }
  return '';
}

// 禁用 GPU 加速以避免 GPU 进程崩溃错误（开发环境）
app.commandLine.appendSwitch('disable-gpu');
app.commandLine.appendSwitch('disable-gpu-compositing');

// ─── 启动画面管理 ──────────────────────────────
let splashWindow = null;

/**
 * 创建启动画面
 */
function createSplashWindow() {
  splashWindow = new BrowserWindow({
    width: 500,
    height: 280,
    frame: false,
    transparent: true,
    alwaysOnTop: true,
    resizable: false,
    skipTaskbar: true,
    backgroundColor: '#00000000', // 透明背景
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
    },
  });

  // 加载本地 HTML 文件作为启动画面
  const splashPath = path.join(__dirname, '../public/loading.html');
  if (fs.existsSync(splashPath)) {
    splashWindow.loadFile(splashPath).then(() => {
      if (!splashWindow || splashWindow.isDestroyed()) return;
      const versionText = JSON.stringify(`Version ${app.getVersion()}`);
      return splashWindow.webContents.executeJavaScript(`
        (function() {
          const versionNode = document.getElementById('app-version');
          if (versionNode) {
            versionNode.textContent = ${versionText};
          }
        })();
      `);
    }).catch((error) => {
      console.warn('[Splash] 写入版本号失败:', error);
    });
    console.log('[Splash] 启动画面已创建');
  } else {
    console.warn('[Splash] 警告: 未找到启动画面文件:', splashPath);
  }

  // 居中显示
  splashWindow.center();
}

/**
 * 关闭启动画面
 */
function closeSplashWindow() {
  if (splashWindow) {
    // 添加淡出动画效果
    splashWindow.webContents.executeJavaScript(`
      document.body.style.transition = 'opacity 0.3s ease-out';
      document.body.style.opacity = '0';
    `).then(() => {
      setTimeout(() => {
        if (splashWindow && !splashWindow.isDestroyed()) {
          splashWindow.close();
          splashWindow = null;
          console.log('[Splash] 启动画面已关闭');
        }
      }, 300);
    }).catch(() => {
      // 如果执行 JS 失败，直接关闭
      if (splashWindow && !splashWindow.isDestroyed()) {
        splashWindow.close();
        splashWindow = null;
      }
    });
  }
}

// ─── 后端服务管理 ──────────────────────────────
let backendProcess = null;
let mainWindow = null; // 全局窗口引用

function resolveVllmUrlForBackend() {
  const defaultUrl = RELEASE_RUNTIME.vllmUrl;
  try {
    if (fs.existsSync(CONFIG_PATH)) {
      const raw = fs.readFileSync(CONFIG_PATH, 'utf-8');
      const settings = JSON.parse(raw);
      // 支持新键 vllmUrl，同时兼容旧键 lmStudioUrl
      const configuredUrl = sanitizeVllmUrl(
        typeof settings?.vllmUrl === 'string'
          ? settings.vllmUrl
          : (typeof settings?.lmStudioUrl === 'string' ? settings.lmStudioUrl : '')
      );
      if (configuredUrl) {
        return configuredUrl;
      }
    }
  } catch (error) {
    console.warn('[Backend] 读取设置中的 vLLM 地址失败，回退到环境变量:', error?.message || error);
  }
  return process.env.VLLM_URL || defaultUrl;
}

function resolveSelectedModelForBackend() {
  try {
    if (fs.existsSync(CONFIG_PATH)) {
      const raw = fs.readFileSync(CONFIG_PATH, 'utf-8');
      const settings = JSON.parse(raw);
      const selectedModel = typeof settings?.selectedModel === 'string'
        ? settings.selectedModel.trim()
        : '';
      if (selectedModel) {
        return selectedModel;
      }
    }
  } catch (error) {
    console.warn('[Backend] 读取设置中的模型名失败，回退到环境变量:', error?.message || error);
  }
  return process.env.VLLM_MODEL || RELEASE_RUNTIME.model;
}

function getBackendLaunchOptions() {
  const resolvedVllmUrl = resolveVllmUrlForBackend();
  const resolvedModel = resolveSelectedModelForBackend();
  if (!IS_DEV) {
    fs.mkdirSync(PACKAGED_BACKEND_DATA_DIR, { recursive: true });
    return {
      command: PACKAGED_BACKEND_EXE,
      args: [],
      cwd: path.dirname(PACKAGED_BACKEND_EXE),
      env: {
        ...process.env,
        PYTHONUNBUFFERED: '1',
        WORKSURFACE_DATA_DIR: PACKAGED_BACKEND_DATA_DIR,
        WORKSURFACE_RESOURCES_DIR: PACKAGED_BACKEND_RESOURCES_DIR,
        WORKSURFACE_SETTINGS_PATH: CONFIG_PATH,
        VLLM_URL: resolvedVllmUrl,
        VLLM_MODEL: resolvedModel,
      },
    };
  }

  return {
    command: 'python',
    args: ['launch.py'],
    cwd: BACKEND_DIR,
    env: {
      ...process.env,
      PYTHONUNBUFFERED: '1',
      WORKSURFACE_SETTINGS_PATH: CONFIG_PATH,
      VLLM_URL: resolvedVllmUrl,
      VLLM_MODEL: resolvedModel,
    },
  };
}

function syncBackendRuntimeSettings() {
  return new Promise((resolve) => {
    const payload = JSON.stringify({
      vllmUrl: resolveVllmUrlForBackend(),
      selectedModel: resolveSelectedModelForBackend(),
    });
    const request = http.request(
      {
        hostname: BACKEND_HOST,
        port: BACKEND_PORT,
        path: '/settings/update',
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(payload),
        },
      },
      (response) => {
        response.resume();
        resolve(response.statusCode === 200);
      }
    );

    request.on('error', () => resolve(false));
    request.setTimeout(2000, () => {
      request.destroy();
      resolve(false);
    });
    request.write(payload);
    request.end();
  });
}

/**
 * 检查后端服务是否正在运行
 */
function checkBackendStatus() {
  return new Promise((resolve) => {
    const req = http.get(`http://${BACKEND_HOST}:${BACKEND_PORT}/health`, (res) => {
      let data = '';
      res.on('data', (chunk) => { data += chunk; });
      res.on('end', () => {
        try {
          const json = JSON.parse(data);
          const isWorkSurfaceBackend =
            json &&
            json.status === 'ok' &&
            (json.service === 'WorkSurfaceBackend' || typeof json.vllm_url === 'string');
          resolve({ running: isWorkSurfaceBackend, status: isWorkSurfaceBackend ? json : null });
        } catch (e) {
          resolve({ running: false, status: null });
        }
      });
    });
    
    req.on('error', () => {
      resolve({ running: false, status: null });
    });
    
    req.setTimeout(2000, () => {
      req.destroy();
      resolve({ running: false, status: null });
    });
  });
}

function cleanupBackendPortProcesses(port) {
  console.log(`[CLEANUP] [Backend] 检查并清理占用 ${port} 端口的进程...`);
  if (process.platform === 'win32') {
    try {
      const netstatOutput = require('child_process').execSync(`netstat -ano | findstr :${port}`, {
        encoding: 'utf-8',
        stdio: ['pipe', 'pipe', 'ignore']
      });

      if (netstatOutput && netstatOutput.trim()) {
        const lines = netstatOutput.trim().split('\n');
        const pids = new Set();

        for (const line of lines) {
          const parts = line.trim().split(/\s+/);
          if (parts.length >= 5) {
            const pid = parseInt(parts[4], 10);
            if (!isNaN(pid) && pid > 0) {
              pids.add(pid);
            }
          }
        }

        for (const pid of pids) {
          console.log(`[CLEANUP] [Backend] 终止占用 ${port} 端口的进程 (PID: ${pid})`);
          try {
            require('child_process').execSync(`taskkill /F /T /PID ${pid}`, {
              stdio: 'ignore'
            });
            console.log(`[OK] [Backend] 已终止进程 ${pid}`);
          } catch (err) {
            console.error(`[WARN] [Backend] 无法终止进程 ${pid}:`, err.message);
          }
        }
      } else {
        console.log(`[OK] [Backend] ${port} 端口未被占用`);
      }
    } catch (error) {
      console.error(`[WARN] [Backend] 清理 ${port} 端口时出错:`, error.message);
    }
    return;
  }

  try {
    const output = require('child_process').execSync(`lsof -ti:${port}`, {
      encoding: 'utf-8',
      stdio: ['pipe', 'pipe', 'ignore']
    });

    if (output && output.trim()) {
      const pids = output.trim().split('\n');
      for (const pid of pids) {
        if (pid) {
          console.log(`[CLEANUP] [Backend] 终止占用 ${port} 端口的进程 (PID: ${pid})`);
          process.kill(parseInt(pid, 10), 'SIGKILL');
          console.log(`[OK] [Backend] 已终止进程 ${pid}`);
        }
      }
    } else {
      console.log(`[OK] [Backend] ${port} 端口未被占用`);
    }
  } catch (error) {
    console.error(`[WARN] [Backend] 清理 ${port} 端口时出错:`, error.message);
  }
}

/**
 * 启动后端服务
 */
async function startBackendService() {
  console.log('\n' + '='.repeat(80));
  console.log('[CHECK] [Backend] 检查后端服务状态...');
  
  // 先检查是否已经在运行
  const status = await checkBackendStatus();
  if (status.running) {
    if (IS_DEV) {
      console.warn('[WARN] [Backend] 开发模式下检测到已有后端实例，强制重启以加载当前工作区最新代码');
      cleanupBackendPortProcesses(BACKEND_PORT);
      await new Promise((resolve) => setTimeout(resolve, 1200));
    } else {
      const synced = await syncBackendRuntimeSettings();
      if (!synced) {
        console.warn('[WARN] [Backend] 后端已运行，但启动期设置同步失败');
      }
      console.log('[OK] [Backend] 后端服务已在运行 (端口 ' + BACKEND_PORT + ')');
      console.log('='.repeat(80) + '\n');
      return true;
    }
  }
  
  console.log('[START] [Backend] 后端服务未运行，正在启动...');
  
  // 检查 backend 目录是否存在
  if (IS_DEV && !fs.existsSync(BACKEND_DIR)) {
    console.error('[ERROR] [Backend] 后端目录不存在:', BACKEND_DIR);
    console.log('='.repeat(80) + '\n');
    return false;
  }
  if (!IS_DEV && !fs.existsSync(PACKAGED_BACKEND_EXE)) {
    console.error('[ERROR] [Backend] 未找到打包后的后端程序:', PACKAGED_BACKEND_EXE);
    dialog.showErrorBox('WorkSurface 启动失败', '未找到安装包内置的后端程序，请重新执行发布构建。');
    console.log('='.repeat(80) + '\n');
    return false;
  }
  
  // 启动 Python 后端服务
  try {
    const launchOptions = getBackendLaunchOptions();
    backendProcess = spawn(launchOptions.command, launchOptions.args, {
      cwd: launchOptions.cwd,
      env: launchOptions.env,
      stdio: ['pipe', 'pipe', 'pipe'],
      detached: false // 不分离进程，随应用一起关闭
    });
    
    console.log('[LAUNCH] [Backend] 后端服务启动中... (PID:', backendProcess.pid + ')');
    console.log('[LAUNCH] [Backend] 启动命令:', launchOptions.command, launchOptions.args.join(' '));
    
    // 监听 stdout
    backendProcess.stdout.on('data', (data) => {
      const output = data.toString().trim();
      if (output) {
        console.log(`[Backend:Out] ${output}`);
        
        // 检测启动完成标志
        if (output.includes('Uvicorn running on')) {
          console.log('[OK] [Backend] 后端服务启动成功！');
          console.log('='.repeat(80) + '\n');
          
          // 通知前端后端已就绪（检查窗口是否仍然存在）
          if (mainWindow && !mainWindow.isDestroyed()) {
            try {
              mainWindow.webContents.send('backend-status', { 
                running: true, 
                message: '后端服务已就绪' 
              });
            } catch (err) {
              console.error('[WARN] 无法向后端发送状态更新:', err.message);
            }
          }
        }
      }
    });
    
    // 监听 stderr
    backendProcess.stderr.on('data', (data) => {
      const error = data.toString().trim();
      if (error) {
        console.error(`[Backend:Err] ${error}`);
      }
    });
    
    // 监听进程退出
    backendProcess.on('close', (code) => {
      console.log(`\n[EXIT] [Backend] 后端服务已退出 (代码: ${code})`);
      backendProcess = null;
      
      // 通知前端后端已停止（检查窗口是否仍然存在）
      if (mainWindow && !mainWindow.isDestroyed()) {
        try {
          mainWindow.webContents.send('backend-status', { 
            running: false, 
            message: '后端服务已停止' 
          });
        } catch (err) {
          console.error('[WARN] 无法向后端发送状态更新:', err.message);
        }
      }
    });
    
    backendProcess.on('error', (err) => {
      console.error('[ERROR] [Backend] 启动失败:', err.message);
      console.log('='.repeat(80) + '\n');
      backendProcess = null;
      
      // 通知前端启动失败（检查窗口是否仍然存在）
      if (mainWindow && !mainWindow.isDestroyed()) {
        try {
          mainWindow.webContents.send('backend-status', { 
            running: false, 
            message: '后端服务启动失败: ' + err.message 
          });
        } catch (sendErr) {
          console.error('[WARN] 无法向后端发送错误状态:', sendErr.message);
        }
      }
      return false;
    });
    
    // 等待服务启动（最多等待10秒）
    for (let i = 0; i < 20; i++) {
      await new Promise(resolve => setTimeout(resolve, 500));
      const status = await checkBackendStatus();
      if (status.running) {
        const synced = await syncBackendRuntimeSettings();
        if (!synced) {
          console.warn('[WARN] [Backend] 后端已启动，但启动期设置同步失败');
        }
        console.log('[OK] [Backend] 后端服务验证通过');
        console.log('='.repeat(80) + '\n');
        return true;
      }
    }
    
    console.error('[TIMEOUT] [Backend] 后端服务启动超时');
    console.log('='.repeat(80) + '\n');
    return false;
    
  } catch (error) {
    console.error('[EXCEPTION] [Backend] 启动异常:', error);
    console.log('='.repeat(80) + '\n');
    return false;
  }
}

/**
 * 停止后端服务
 */
function stopBackendService() {
  console.log('\n[STOP] [Backend] 正在停止后端服务...');
  
  // 1. 先尝试停止由 Electron 启动的后端进程
  if (backendProcess) {
    console.log('[STOP] [Backend] 停止 Electron 管理的后端进程 (PID:', backendProcess.pid + ')');
    
    // Windows 下使用 taskkill 强制终止进程树
    if (process.platform === 'win32') {
      try {
        require('child_process').execSync(`taskkill /F /T /PID ${backendProcess.pid}`, {
          stdio: 'ignore'
        });
        console.log('[OK] [Backend] Electron 管理的后端进程已停止');
      } catch (error) {
        console.error('[WARN] [Backend] 停止 Electron 管理的进程时出错:', error.message);
      }
    } else {
      // Unix 系统
      backendProcess.kill('SIGTERM');
      console.log('[OK] [Backend] Electron 管理的后端进程已停止');
    }
    
    backendProcess = null;
  } else {
    console.log('[INFO] [Backend] 没有 Electron 管理的后端进程');
  }
  
  // 2. 强制清理所有占用当前后端端口的进程
  cleanupBackendPortProcesses(BACKEND_PORT);
  
  console.log('[OK] [Backend] 后端服务清理完成');
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 900,
    minHeight: 640,
    frame: false, // 无边框窗口
    backgroundColor: '#1a1a2e',
    show: false, // 初始不显示，等加载完成后显示
    icon: APP_ICON_PATH,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      preload: path.join(__dirname, 'preload.js'),
    },
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    const uploadedFilePath = resolveUploadedFilePathFromUrl(url);
    if (uploadedFilePath && fs.existsSync(uploadedFilePath)) {
      shell.openPath(uploadedFilePath).catch((error) => {
        console.error('[Main] 打开上传文件失败:', error);
      });
      return { action: 'deny' };
    }
    if (/^https?:\/\//i.test(String(url || '').trim())) {
      shell.openExternal(url).catch((error) => {
        console.error('[Main] 打开外部链接失败:', error);
      });
      return { action: 'deny' };
    }
    return { action: 'deny' };
  });

  // 监听页面加载完成
  mainWindow.webContents.on('did-finish-load', () => {
    console.log('[Main] 主窗口页面加载完成');
    
    // 延迟一下确保内容渲染完成，然后关闭启动画面并显示主窗口
    setTimeout(() => {
      closeSplashWindow();
      
      // 显示主窗口
      if (mainWindow && !mainWindow.isDestroyed()) {
        mainWindow.show();
        console.log('[Main] 主窗口已显示');
      }
    }, 500); // 500ms 延迟，让启动画面的淡出动画更自然
  });

  // 处理加载失败的情况
  mainWindow.webContents.on('did-fail-load', (event, errorCode, errorDescription) => {
    console.error('[Main] 页面加载失败:', errorCode, errorDescription);
    // 即使加载失败也关闭启动画面，避免卡住
    closeSplashWindow();
  });

  if (!IS_DEV) {
    if (fs.existsSync(RENDERER_INDEX_PATH)) {
      mainWindow.loadFile(RENDERER_INDEX_PATH);
    } else {
      console.error('[Main] 未找到打包后的前端入口:', RENDERER_INDEX_PATH);
      dialog.showErrorBox('WorkSurface 启动失败', '未找到打包后的前端页面，请重新执行发布构建。');
      const errorHtml = encodeURIComponent('<h2>WorkSurface 启动失败</h2><p>未找到打包后的前端页面，请重新执行发布构建。</p>');
      mainWindow.loadURL(`data:text/html;charset=utf-8,${errorHtml}`);
    }
  } else {
    mainWindow.loadURL(RENDERER_DEV_URL);
  }
  
  // F12 快捷键切换开发者工具
  mainWindow.webContents.on('before-input-event', (event, input) => {
    if (input.key === 'F12' && !input.ctrl && !input.alt && !input.meta) {
      event.preventDefault();
      const isOpen = mainWindow.webContents.isDevToolsOpened();
      if (isOpen) {
        mainWindow.webContents.closeDevTools();
      } else {
        mainWindow.webContents.openDevTools();
      }
    }
  });
}

// 窗口控制 IPC
ipcMain.on('window-minimize', (event) => {
  if (mainWindow) mainWindow.minimize();
});

ipcMain.on('window-maximize', (event) => {
  if (mainWindow) {
    if (mainWindow.isMaximized()) {
      mainWindow.unmaximize();
    } else {
      mainWindow.maximize();
    }
  }
});

ipcMain.on('window-close', (event) => {
  if (mainWindow) mainWindow.close();
});

// 文件夹选择 IPC
ipcMain.handle('select-folder', async (event, type) => {
  const result = await dialog.showOpenDialog({
    properties: ['openDirectory'],
    title: `选择${type === 'document' ? '文档管理' : type === 'media' ? '多媒体生成' : '报告生成'}路径`,
  });
  
  if (!result.canceled && result.filePaths.length > 0) {
    return result.filePaths[0];
  }
  return null;
});

function collectUploadSourceFiles(targetPath, relativePath = path.basename(targetPath)) {
  if (!targetPath || !fs.existsSync(targetPath)) {
    return [];
  }

  const stats = fs.statSync(targetPath);
  if (stats.isFile()) {
    return [{
      name: path.basename(targetPath),
      path: targetPath,
      relativePath: relativePath.replace(/\\/g, '/'),
      size: stats.size,
      lastModified: Number(stats.mtimeMs) || Date.now(),
      dataBase64: fs.readFileSync(targetPath).toString('base64'),
    }];
  }

  if (!stats.isDirectory()) {
    return [];
  }

  const entries = fs.readdirSync(targetPath, { withFileTypes: true });
  const files = [];

  for (const entry of entries) {
    const childPath = path.join(targetPath, entry.name);
    const childRelativePath = path.join(relativePath, entry.name);
    files.push(...collectUploadSourceFiles(childPath, childRelativePath));
  }

  return files;
}

ipcMain.handle('pick-upload-sources', async () => {
  const pickerWindow = BrowserWindow.getFocusedWindow() || mainWindow || undefined;

  const selectionMode = await dialog.showMessageBox(pickerWindow, {
    type: 'question',
    buttons: ['选择文件', '选择文件夹', '取消'],
    defaultId: 0,
    cancelId: 2,
    title: '上传素材',
    message: '请选择要导入的内容',
    detail: '支持直接选择文件，或选择文件夹后自动导入其中所有文件。',
    noLink: true,
  });

  if (selectionMode.response === 2) {
    return [];
  }

  const chooseFolder = selectionMode.response === 1;
  const result = await dialog.showOpenDialog(pickerWindow, {
    properties: chooseFolder ? ['openDirectory', 'multiSelections'] : ['openFile', 'multiSelections'],
    title: chooseFolder ? '选择要上传的文件夹' : '选择要上传的文件',
  });

  if (result.canceled || result.filePaths.length === 0) {
    return [];
  }

  const payload = [];
  for (const selectedPath of result.filePaths) {
    try {
      payload.push(...collectUploadSourceFiles(selectedPath));
    } catch (error) {
      console.warn('[pick-upload-sources] 跳过无法读取的路径:', selectedPath, error.message);
    }
  }

  return payload;
});

function downloadUrlToBuffer(targetUrl) {
  return new Promise((resolve, reject) => {
    try {
      const normalizedUrl = normalizeLoopbackUrl(targetUrl);
      const parsedUrl = new URL(normalizedUrl);
      const client = parsedUrl.protocol === 'https:' ? https : http;

      const request = client.get(parsedUrl, (response) => {
        if (response.statusCode >= 300 && response.statusCode < 400 && response.headers.location) {
          response.resume();
          const redirectUrl = new URL(response.headers.location, normalizedUrl).toString();
          downloadUrlToBuffer(redirectUrl).then(resolve).catch(reject);
          return;
        }

        if (response.statusCode !== 200) {
          response.resume();
          reject(new Error(`下载失败，状态码: ${response.statusCode}`));
          return;
        }

        const chunks = [];
        response.on('data', (chunk) => chunks.push(chunk));
        response.on('end', () => resolve(Buffer.concat(chunks)));
      });

      request.on('error', reject);
    } catch (error) {
      reject(error);
    }
  });
}

function normalizeLoopbackUrl(targetUrl) {
  if (!targetUrl || typeof targetUrl !== 'string') return targetUrl;

  try {
    const parsedUrl = new URL(targetUrl);
    if (parsedUrl.hostname === 'localhost') {
      parsedUrl.hostname = '127.0.0.1';
    }
    return parsedUrl.toString();
  } catch {
    return targetUrl;
  }
}

function normalizeVllmBaseUrl(url) {
  const trimmed = String(url || '').trim().replace(/\/+$/, '');
  if (!trimmed) return '';
  if (trimmed.endsWith('/models')) return trimmed.slice(0, -'/models'.length);
  if (trimmed.endsWith('/chat/completions')) return trimmed.slice(0, -'/chat/completions'.length);
  if (trimmed.endsWith('/completions')) return trimmed.slice(0, -'/completions'.length);
  return trimmed;
}

function buildVllmModelsUrlCandidates(url) {
  const baseUrl = normalizeVllmBaseUrl(url);
  if (!baseUrl) return [];
  const candidates = baseUrl.endsWith('/v1')
    ? [`${baseUrl}/models`]
    : [`${baseUrl}/v1/models`, `${baseUrl}/models`];
  return Array.from(new Set(candidates.map((item) => item.replace(/\/+$/, ''))));
}

function requestJsonFromUrl(targetUrl) {
  return new Promise((resolve, reject) => {
    try {
      const normalizedUrl = normalizeLoopbackUrl(targetUrl);
      const parsedUrl = new URL(normalizedUrl);
      const client = parsedUrl.protocol === 'https:' ? https : http;

      const request = client.get(parsedUrl, (response) => {
        if (response.statusCode >= 300 && response.statusCode < 400 && response.headers.location) {
          response.resume();
          const redirectUrl = new URL(response.headers.location, normalizedUrl).toString();
          requestJsonFromUrl(redirectUrl).then(resolve).catch(reject);
          return;
        }

        if (response.statusCode !== 200) {
          response.resume();
          reject(new Error(`HTTP ${response.statusCode}`));
          return;
        }

        const chunks = [];
        response.on('data', (chunk) => chunks.push(chunk));
        response.on('end', () => {
          try {
            const text = Buffer.concat(chunks).toString('utf-8');
            resolve(JSON.parse(text));
          } catch (error) {
            reject(new Error('模型服务返回了无法解析的 JSON'));
          }
        });
      });

      request.on('error', reject);
      request.setTimeout(10000, () => {
        request.destroy(new Error('连接模型服务超时'));
      });
    } catch (error) {
      reject(error);
    }
  });
}

ipcMain.handle('save-media-from-url', async (event, { url, defaultFileName, sourcePath }) => {
  try {
    const suggestedName = typeof defaultFileName === 'string' && defaultFileName.trim()
      ? defaultFileName.trim()
      : `image_${Date.now()}.png`;

    const saveResult = await dialog.showSaveDialog({
      title: '选择图片保存路径',
      defaultPath: suggestedName,
      filters: [
        { name: '图片文件', extensions: ['png', 'jpg', 'jpeg', 'webp', 'gif'] },
        { name: '所有文件', extensions: ['*'] },
      ],
    });

    if (saveResult.canceled || !saveResult.filePath) {
      return { success: false, cancelled: true };
    }

    const normalizedSourcePath = typeof sourcePath === 'string' ? sourcePath.trim() : '';

    if (normalizedSourcePath && fs.existsSync(normalizedSourcePath)) {
      fs.copyFileSync(normalizedSourcePath, saveResult.filePath);
      return { success: true, filePath: saveResult.filePath };
    }

    if (!url || typeof url !== 'string') {
      return { success: false, error: '缺少图片地址' };
    }

    const fileBuffer = await downloadUrlToBuffer(url);
    fs.writeFileSync(saveResult.filePath, fileBuffer);
    return { success: true, filePath: saveResult.filePath };
  } catch (error) {
    console.error('[SaveMedia] 保存图片失败:', error);
    return { success: false, error: error.message };
  }
});

ipcMain.handle('fetch-vllm-models', async (event, vllmUrl) => {
  const candidates = buildVllmModelsUrlCandidates(vllmUrl);
  if (!candidates.length) {
    throw new Error('请先填写模型服务地址');
  }

  let lastError = null;
  for (const modelsUrl of candidates) {
    try {
      return await requestJsonFromUrl(modelsUrl);
    } catch (error) {
      lastError = error;
    }
  }

  throw new Error(lastError?.message || '无法连接模型服务');
});

// 读取目录文件列表 IPC（按层读取；初次加载可跳过大小/时间等详细信息）
ipcMain.handle('read-directory', async (event, dirPath, options = {}) => {
  try {
    if (!dirPath || !fs.existsSync(dirPath)) {
      return [];
    }

    const includeDetails = Boolean(options.includeDetails);
    const results = [];

    const items = fs.readdirSync(dirPath, { withFileTypes: true });

    for (const item of items) {
      const fullPath = path.join(dirPath, item.name);
      const isDirectory = item.isDirectory();

      try {
        const info = {
          name: item.name,
          path: fullPath,
          relativePath: item.name,
          isDirectory,
          hasDetails: includeDetails
        };

        if (isDirectory) {
          try {
            info.childCount = fs.readdirSync(fullPath, { withFileTypes: true }).length;
          } catch (countError) {
            info.childCount = 0;
          }
        }

        if (includeDetails) {
          const stats = fs.statSync(fullPath);
          info.size = isDirectory ? 0 : stats.size;
          info.modifiedTime = stats.mtime.toISOString();
        }

        results.push(info);
      } catch (itemError) {
        console.warn('[read-directory] 跳过无法读取的项目:', fullPath, itemError.message);
      }
    }
    
    return results;
  } catch (error) {
    console.error('读取目录失败:', error);
    return [];
  }
});

// 打开文件 IPC
ipcMain.handle('open-file', async (event, filePath) => {
  try {
    if (!filePath || !fs.existsSync(filePath)) {
      return false;
    }
    
    await shell.openPath(filePath);
    return true;
  } catch (error) {
    console.error('打开文件失败:', error);
    return false;
  }
});

ipcMain.handle('open-uploaded-file', async (event, storedName) => {
  try {
    const normalizedName = typeof storedName === 'string' ? storedName.trim() : '';
    const uploadsDir = getBackendUploadsDir();
    const targetPath = normalizedName ? path.join(uploadsDir, normalizedName) : '';
    if (!targetPath || !fs.existsSync(targetPath)) {
      return false;
    }

    await shell.openPath(targetPath);
    return true;
  } catch (error) {
    console.error('打开托管文件失败:', error);
    return false;
  }
});

ipcMain.handle('open-external', async (event, rawUrl) => {
  try {
    const url = String(rawUrl || '').trim();
    if (!url) {
      return false;
    }
    if (!/^https?:\/\//i.test(url)) {
      console.warn('拒绝打开非 http(s) 外链:', url);
      return false;
    }

    await shell.openExternal(url);
    return true;
  } catch (error) {
    console.error('打开外部链接失败:', error);
    return false;
  }
});

ipcMain.handle('save-file-as', async (event, payload) => {
  try {
    const sourcePath = String(payload?.sourcePath || '').trim();
    const defaultFileName = String(payload?.defaultFileName || '').trim();
    if (!sourcePath || !fs.existsSync(sourcePath)) {
      return { success: false, error: 'source_not_found' };
    }

    const result = await dialog.showSaveDialog({
      defaultPath: path.join(app.getPath('downloads'), defaultFileName || path.basename(sourcePath)),
      properties: ['createDirectory', 'showOverwriteConfirmation'],
    });
    if (result.canceled || !result.filePath) {
      return { success: false, cancelled: true };
    }

    fs.copyFileSync(sourcePath, result.filePath);
    return { success: true, filePath: result.filePath };
  } catch (error) {
    console.error('另存失败:', error);
    return { success: false, error: String(error?.message || error) };
  }
});

ipcMain.handle('save-uploaded-file-as', async (event, payload) => {
  try {
    const storedName = String(payload?.storedName || '').trim();
    const defaultFileName = String(payload?.defaultFileName || '').trim();
    if (!storedName) {
      return { success: false, error: 'invalid_stored_name' };
    }

    const uploadsDir = getBackendUploadsDir();
    const sourcePath = path.join(uploadsDir, storedName);
    if (!fs.existsSync(sourcePath)) {
      return { success: false, error: 'source_not_found' };
    }

    const result = await dialog.showSaveDialog({
      defaultPath: path.join(app.getPath('downloads'), defaultFileName || path.basename(sourcePath)),
      properties: ['createDirectory', 'showOverwriteConfirmation'],
    });
    if (result.canceled || !result.filePath) {
      return { success: false, cancelled: true };
    }

    fs.copyFileSync(sourcePath, result.filePath);
    return { success: true, filePath: result.filePath };
  } catch (error) {
    console.error('另存托管文件失败:', error);
    return { success: false, error: String(error?.message || error) };
  }
});

ipcMain.handle('get-file-size', async (event, filePath) => {
  try {
    if (!filePath || typeof filePath !== 'string') {
      return null;
    }

    const normalizedPath = filePath.trim();
    if (!normalizedPath || !fs.existsSync(normalizedPath)) {
      return null;
    }

    const stats = fs.statSync(normalizedPath);
    if (!stats.isFile()) {
      return null;
    }

    return stats.size;
  } catch {
    return null;
  }
});

// 开始拖拽文件 IPC
ipcMain.on('start-drag', (event, filePath) => {
  try {
    if (!filePath || !fs.existsSync(filePath)) {
      console.error('[Drag] 文件不存在:', filePath);
      return;
    }
    
    if (event.sender && !event.sender.isDestroyed()) {
      // 使用小尺寸的拖拽图标（64x64），避免显示异常
      const iconPath = path.join(__dirname, '../public/drag-icon.png');
      const iconExists = fs.existsSync(iconPath);
      
      console.log('[Drag] 开始拖拽文件:', filePath);
      console.log('[Drag] 图标路径:', iconPath, '存在:', iconExists);
      
      // 如果图标存在则使用，否则不使用图标（系统会显示默认的文件图标）
      const dragOptions = {
        file: filePath
      };
      
      if (iconExists) {
        const icon = nativeImage.createFromPath(iconPath);
        if (!icon.isEmpty()) {
          dragOptions.icon = icon;
          console.log('[Drag] 使用自定义拖拽图标');
        } else {
          console.log('[Drag] 拖拽图标为空，将使用系统默认图标');
        }
      } else {
        console.log('[Drag] 未找到拖拽图标，将使用系统默认图标');
      }
      
      event.sender.startDrag(dragOptions);
      console.log('[Drag] 拖拽启动成功');
    }
  } catch (error) {
    console.error('[Drag] 开始拖拽失败:', error);
  }
});

// 移动文件到目标文件夹 IPC
ipcMain.handle('move-file', async (event, { sourcePath, targetDir }) => {
  try {
    console.log('[MoveFile] 源文件:', sourcePath);
    console.log('[MoveFile] 目标目录:', targetDir);
    
    // 验证源文件是否存在
    if (!sourcePath || !fs.existsSync(sourcePath)) {
      console.error('[MoveFile] 源文件不存在:', sourcePath);
      return { success: false, error: '源文件不存在' };
    }
    
    // 验证目标目录是否存在
    if (!targetDir || !fs.existsSync(targetDir)) {
      console.error('[MoveFile] 目标目录不存在:', targetDir);
      return { success: false, error: '目标目录不存在' };
    }
    
    // 获取文件名
    const fileName = path.basename(sourcePath);
    const targetPath = path.join(targetDir, fileName);
    
    console.log('[MoveFile] 目标路径:', targetPath);
    
    // 检查目标文件是否已存在
    if (fs.existsSync(targetPath)) {
      console.error('[MoveFile] 目标文件已存在:', targetPath);
      return { success: false, error: '目标文件已存在' };
    }
    
    // 移动文件
    fs.renameSync(sourcePath, targetPath);
    console.log('[MoveFile] 文件移动成功');
    
    return { success: true, newPath: targetPath };
  } catch (error) {
    console.error('[MoveFile] 移动文件失败:', error);
    return { success: false, error: error.message };
  }
});

// 配置文件路径已移至文件顶部（CONFIG_PATH, APP_STATE_PATH）
const APP_STATE_SCHEMA_VERSION = 2;
const LEGACY_DOCUMENT_LIST_KEYS = [
  'selectedPathId',
  'sortBy',
  'searchKeyword',
  'collapsedGroups',
  'allCollapsed',
  'listWidth',
  'rightPanelWidth'
];

async function ensureParentDir(filePath) {
  const dirPath = path.dirname(filePath);
  await fs.promises.mkdir(dirPath, { recursive: true });
}

async function safeReadJson(filePath, fallback = {}) {
  try {
    const data = await fs.promises.readFile(filePath, 'utf-8');
    return JSON.parse(data);
  } catch (error) {
    if (error.code !== 'ENOENT') {
      console.error('[Storage] 读取 JSON 失败:', filePath, error);
    }
    return fallback;
  }
}

async function atomicWriteJson(filePath, data) {
  await ensureParentDir(filePath);
  const tempPath = `${filePath}.tmp`;
  const content = JSON.stringify(data, null, 2);
  await fs.promises.writeFile(tempPath, content, 'utf-8');

  try {
    await fs.promises.rename(tempPath, filePath);
  } catch (error) {
    if (process.platform === 'win32' && (error.code === 'EEXIST' || error.code === 'EPERM')) {
      await fs.promises.rm(filePath, { force: true });
      await fs.promises.rename(tempPath, filePath);
      return;
    }
    throw error;
  }
}

const SUPPORTED_SEARCH_ENGINES = new Set(['auto', '360', 'sogou', 'bing', 'shenma']);

function sanitizeVllmUrl(value) {
  if (typeof value !== 'string') {
    return '';
  }
  let normalized = value.trim();
  while (normalized.length >= 2) {
    const first = normalized[0];
    const last = normalized[normalized.length - 1];
    const wrappedByPair =
      (first === '`' && last === '`') ||
      (first === '"' && last === '"') ||
      (first === "'" && last === "'");
    if (!wrappedByPair) {
      break;
    }
    normalized = normalized.slice(1, -1).trim();
  }
  return normalized.replace(/\s+/g, '').replace(/\/+$/, '');
}

function normalizeSearchEngineSetting(value) {
  const normalized = typeof value === 'string' ? value.trim().toLowerCase() : '';
  if (!normalized || normalized === 'baidu') {
    return 'auto';
  }
  return SUPPORTED_SEARCH_ENGINES.has(normalized) ? normalized : 'auto';
}

function pickLegacyDocumentListState(rawState) {
  const documentListState = {};
  LEGACY_DOCUMENT_LIST_KEYS.forEach((key) => {
    if (rawState[key] !== undefined) {
      documentListState[key] = rawState[key];
    }
  });
  return documentListState;
}

function normalizeAppStateRoot(rawState) {
  if (!rawState || typeof rawState !== 'object' || Array.isArray(rawState)) {
    return {
      schemaVersion: APP_STATE_SCHEMA_VERSION,
      namespaces: {}
    };
  }

  if (rawState.namespaces && typeof rawState.namespaces === 'object' && !Array.isArray(rawState.namespaces)) {
    return {
      schemaVersion: typeof rawState.schemaVersion === 'number' ? rawState.schemaVersion : APP_STATE_SCHEMA_VERSION,
      lastSaved: rawState.lastSaved,
      namespaces: rawState.namespaces
    };
  }

  const namespaces = {};
  if (rawState.activeTab !== undefined) {
    namespaces.mainPage = {
      activeTab: rawState.activeTab
    };
  }

  const legacyDocumentListState = pickLegacyDocumentListState(rawState);
  if (Object.keys(legacyDocumentListState).length > 0) {
    namespaces.documentList = legacyDocumentListState;
  }

  return {
    schemaVersion: APP_STATE_SCHEMA_VERSION,
    lastSaved: rawState.lastSaved,
    namespaces
  };
}

// 保存设置 IPC（仅保存配置项）
ipcMain.handle('get-app-version', async () => {
  try {
    return { success: true, version: app.getVersion() };
  } catch (error) {
    console.error('[App] 读取版本号失败:', error);
    return { success: false, version: '', error: error.message };
  }
});

ipcMain.handle('save-settings', async (event, settings) => {
  try {
    const sanitizedVllmUrl = sanitizeVllmUrl(settings?.vllmUrl ?? settings?.lmStudioUrl);
    const selectedModel = typeof settings?.selectedModel === 'string' ? settings.selectedModel.trim() : '';
    const normalizedSettings = {
      ...settings,
      vllmUrl: sanitizedVllmUrl,
      searchEngine: normalizeSearchEngineSetting(settings?.searchEngine),
    };
    await atomicWriteJson(CONFIG_PATH, normalizedSettings);
    if (sanitizedVllmUrl) {
      process.env.VLLM_URL = sanitizedVllmUrl;
    }
    if (selectedModel) {
      process.env.VLLM_MODEL = selectedModel;
    }
    console.log('[Settings] 设置已保存:', normalizedSettings);
    return { success: true };
  } catch (error) {
    console.error('[Settings] 保存设置失败:', error);
    return { success: false, error: error.message };
  }
});

// 保存应用状态 IPC（保存UI状态）
ipcMain.handle('save-app-state', async (event, payload = {}) => {
  try {
    const namespace = typeof payload.namespace === 'string' ? payload.namespace.trim() : '';
    const state = payload.state;

    if (!namespace) {
      return { success: false, error: '缺少应用状态命名空间' };
    }
    if (!state || typeof state !== 'object' || Array.isArray(state)) {
      return { success: false, error: '应用状态必须是对象' };
    }

    const currentRoot = normalizeAppStateRoot(await safeReadJson(APP_STATE_PATH, {}));
    const nextRoot = {
      schemaVersion: APP_STATE_SCHEMA_VERSION,
      namespaces: {
        ...currentRoot.namespaces,
        [namespace]: {
          ...(currentRoot.namespaces?.[namespace] || {}),
          ...state
        }
      },
      lastSaved: new Date().toISOString()
    };

    await atomicWriteJson(APP_STATE_PATH, nextRoot);
    console.log(`[AppState:Save] 应用状态已保存: ${namespace}`);
    return { success: true };
  } catch (error) {
    console.error('[AppState:Save] 保存应用状态失败:', error);
    return { success: false, error: error.message };
  }
});

// 加载设置 IPC
ipcMain.handle('load-settings', async () => {
  try {
    if (fs.existsSync(CONFIG_PATH)) {
      const settings = await safeReadJson(CONFIG_PATH, {});
      // 迁移旧设置键名: lmStudioUrl → vllmUrl, lmStudioModelsCache → vllmModelsCache
      let migrated = false;
      if (settings.lmStudioUrl && !settings.vllmUrl) {
        settings.vllmUrl = settings.lmStudioUrl;
        delete settings.lmStudioUrl;
        migrated = true;
      }
      if (settings.lmStudioModelsCache && !settings.vllmModelsCache) {
        settings.vllmModelsCache = settings.lmStudioModelsCache;
        delete settings.lmStudioModelsCache;
        migrated = true;
      }
      const sanitizedVllmUrl = sanitizeVllmUrl(settings.vllmUrl);
      if (settings.vllmUrl !== sanitizedVllmUrl) {
        settings.vllmUrl = sanitizedVllmUrl;
        migrated = true;
      }
      const normalizedSearchEngine = normalizeSearchEngineSetting(settings.searchEngine);
      if (settings.searchEngine !== normalizedSearchEngine) {
        settings.searchEngine = normalizedSearchEngine;
        migrated = true;
      }
      if (migrated) {
        await atomicWriteJson(CONFIG_PATH, settings);
        console.log('[Settings] ✅ 已迁移旧设置键名 (lmStudioUrl → vllmUrl)');
      }
      console.log('[Settings] 设置已加载:', settings);
      return settings;
    }
    console.log('[Settings] 配置文件不存在，返回默认值');
    return {};
  } catch (error) {
    console.error('[Settings] 加载设置失败:', error);
    return {};
  }
});

// 加载应用状态 IPC
ipcMain.handle('load-app-state', async (event, namespace) => {
  try {
    const rootState = normalizeAppStateRoot(await safeReadJson(APP_STATE_PATH, {}));
    if (typeof namespace === 'string' && namespace.trim()) {
      console.log(`[AppState:Load] 命名空间状态已加载: ${namespace}`);
      return rootState.namespaces?.[namespace] || {};
    }
    console.log('[AppState:Load] 应用状态已加载');
    return rootState;
  } catch (error) {
    console.error('[AppState:Load] 加载应用状态失败:', error);
    return {};
  }
});

app.whenReady().then(async () => {
  if (process.platform === 'win32') {
    app.setAppUserModelId(WINDOWS_APP_ID);
  }

  // 1. 先创建启动画面
  createSplashWindow();
  
  // 2. 启动后端服务
  await startBackendService();
  
  // 3. 然后创建主窗口（会在页面加载完成后自动显示并关闭启动画面）
  createWindow();
});

app.on('window-all-closed', () => {
  // 停止后端服务
  stopBackendService();
  
  if (process.platform !== 'darwin') app.quit();
});

// 应用退出前确保后端服务已停止
app.on('before-quit', () => {
  stopBackendService();
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow();
});
