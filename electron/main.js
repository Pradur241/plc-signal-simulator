'use strict';

const { app, BrowserWindow, dialog, shell } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');

let backend = null;
let mainWindow = null;
let stdoutBuf = '';
let stderrBuf = '';
let loaded = false;
let quitting = false;
let startFailed = false;

const DEV = !app.isPackaged;

function backendExecutable() {
  const dir = DEV
    ? path.join(__dirname, '..', 'dist', 's7sim-backend')
    : path.join(process.resourcesPath, 'backend');
  const name = process.platform === 'win32' ? 's7sim-backend.exe' : 's7sim-backend';
  return path.join(dir, name);
}

function configFile() {
  const dir = app.getPath('userData');
  fs.mkdirSync(dir, { recursive: true });
  const target = path.join(dir, 'signals.gui.json');
  const src = DEV
    ? path.join(__dirname, '..', 'bin', 'signals.gui.json')
    : path.join(process.resourcesPath, 'config', 'signals.gui.json');
  if (!fs.existsSync(target)) {
    try {
      fs.copyFileSync(src, target);
    } catch (err) {
      // 复制失败时由后端使用内置默认信号
      console.warn('[shell] 配置文件复制失败:', err.message);
    }
  } else {
    // 迁移：S7 虚拟服务端默认端口由旧值 1102 升级为 102。
    // 仅迁移恰好等于旧默认值的情况，不覆盖用户自定义的其他端口。
    try {
      const cfg = JSON.parse(fs.readFileSync(target, 'utf8'));
      if (cfg.server && String(cfg.server.port) === '1102') {
        cfg.server.port = '102';
        fs.writeFileSync(target, JSON.stringify(cfg, null, 2) + '\n', 'utf8');
        console.warn('[shell] 已迁移 S7 端口 1102 -> 102');
      }
    } catch (err) {
      console.warn('[shell] 配置迁移检查跳过:', err.message);
    }
  }
  return target;
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1180,
    height: 780,
    minWidth: 900,
    minHeight: 600,
    show: false,
    title: 'S7 / Modbus 信号模拟器',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: false
    }
  });

  mainWindow.once('ready-to-show', () => {
    if (!loaded) {
      mainWindow.loadFile(path.join(__dirname, 'loading.html'));
    }
    mainWindow.show();
  });
  mainWindow.on('closed', () => { mainWindow = null; });
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: 'deny' };
  });
}

function startBackend() {
  const exe = backendExecutable();
  if (!fs.existsSync(exe)) {
    startFailed = true;
    dialog.showErrorBox(
      '后端缺失',
      `未找到 ${exe}\n请先运行 scripts/build_backend 生成后端，或使用源码模式启动。`
    );
    app.quit();
    return;
  }

  const args = ['--config', configFile(), '--web-port', '0', '--no-browser'];
  backend = spawn(exe, args, {
    cwd: path.dirname(exe),
    windowsHide: true,
    env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
    stdio: ['ignore', 'pipe', 'pipe']
  });

  backend.stdout.setEncoding('utf8');
  backend.stdout.on('data', (chunk) => {
    stdoutBuf += String(chunk);
    process.stdout.write(`[backend] ${chunk}`);
    const m = stdoutBuf.match(/S7SIM_READY\s+http:\/\/127\.0\.0\.1:(\d+)\//);
    if (m && !loaded && mainWindow) {
      loaded = true;
      mainWindow.loadURL(`http://127.0.0.1:${m[1]}/`);
    }
    if (stdoutBuf.length > 8192) stdoutBuf = stdoutBuf.slice(-4096);
  });

  backend.stderr.setEncoding('utf8');
  backend.stderr.on('data', (chunk) => {
    stderrBuf += String(chunk);
    process.stderr.write(`[backend:err] ${chunk}`);
    if (stderrBuf.length > 8192) stderrBuf = stderrBuf.slice(-4096);
  });

  backend.on('error', (err) => {
    startFailed = true;
    dialog.showErrorBox('后端启动失败', String(err));
  });

  backend.on('exit', (code) => {
    backend = null;
    if (code !== 0 && !quitting && !startFailed) {
      dialog.showErrorBox('后端退出', `退出码 ${code}\n${stderrBuf.slice(-800)}`);
    }
    if (quitting || !mainWindow) app.quit();
  });
}

function stopBackend() {
  quitting = true;
  if (backend && backend.exitCode === null) {
    backend.kill();
  }
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(() => {
    createWindow();
    startBackend();
  });

  app.on('before-quit', stopBackend);
  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit();
  });
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
      if (!backend && !startFailed) startBackend();
    }
  });
}
