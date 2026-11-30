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

// 产品名同时决定 userData 目录与窗口/任务栏名称，dev 与打包保持一致。
app.setName('Signal Forge');

function backendExecutable() {
  const dir = DEV
    ? path.join(__dirname, '..', 'dist', 'signal-forge-backend')
    : path.join(process.resourcesPath, 'backend');
  const name = process.platform === 'win32' ? 'signal-forge-backend.exe' : 'signal-forge-backend';
  return path.join(dir, name);
}

// 后端启动方式：优先用冻结二进制；Linux 无冻结后端时回退到系统 python3 + 随包源码。
function backendLaunch() {
  const frozen = backendExecutable();
  if (fs.existsSync(frozen)) {
    return { cmd: frozen, args: [], cwd: path.dirname(frozen), env: {} };
  }
  if (process.platform === 'linux') {
    const src = DEV
      ? path.join(__dirname, '..')
      : path.join(process.resourcesPath, 'src');
    if (fs.existsSync(path.join(src, 's7sim', '__main__.py'))) {
      return {
        cmd: 'python3',
        args: ['-m', 's7sim'],
        cwd: src,
        env: {
          PYTHONPATH: [src, path.join(src, 'vendor')].join(path.delimiter)
        }
      };
    }
  }
  return null;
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
      adjustPortForLinux(target);
    } catch (err) {
      // 复制失败时由后端使用内置默认信号
      console.warn('[shell] 配置文件复制失败:', err.message);
    }
  } else {
    adjustPortForLinux(target);
  }
  return target;
}

// 端口策略：非 Linux 保持 1102 -> 102 升级；Linux 非 root 无法绑定 <1024，反向降级到 1102。
function adjustPortForLinux(target) {
  const nonRootLinux = process.platform === 'linux'
    && typeof process.getuid === 'function' && process.getuid() !== 0;
  try {
    const cfg = JSON.parse(fs.readFileSync(target, 'utf8'));
    const port = cfg.server && Number(cfg.server.port);
    let changed = false;
    if (!nonRootLinux && String(port) === '1102') {
      cfg.server.port = '102';
      changed = true;
      console.warn('[shell] 已迁移 S7 端口 1102 -> 102');
    } else if (nonRootLinux && port >= 1 && port < 1024) {
      cfg.server.port = '1102';
      changed = true;
      console.warn(`[shell] Linux 非 root 用户不能绑定特权端口 ${port}，已改用 1102；如需 102 请用 setcap 授权或以 root 运行`);
    }
    if (changed) fs.writeFileSync(target, JSON.stringify(cfg, null, 2) + '\n', 'utf8');
  } catch (err) {
    console.warn('[shell] 配置端口检查跳过:', err.message);
  }
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1240,
    height: 820,
    minWidth: 900,
    minHeight: 600,
    show: false,
    title: 'Signal Forge',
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
  const launch = backendLaunch();
  if (!launch) {
    startFailed = true;
    dialog.showErrorBox(
      '后端缺失',
      `未找到冻结后端（${backendExecutable()}），且 Linux 源码回退不可用。\n请先运行 scripts/build_backend.py 生成后端。`
    );
    app.quit();
    return;
  }

  const args = launch.args.concat(['--config', configFile(), '--web-port', '0', '--no-browser']);
  backend = spawn(launch.cmd, args, {
    cwd: launch.cwd,
    windowsHide: true,
    env: { ...process.env, ...launch.env, PYTHONIOENCODING: 'utf-8' },
    stdio: ['ignore', 'pipe', 'pipe']
  });

  backend.stdout.setEncoding('utf8');
  backend.stdout.on('data', (chunk) => {
    stdoutBuf += String(chunk);
    process.stdout.write(`[backend] ${chunk}`);
    const m = stdoutBuf.match(/(?:SIGNALFORGE|S7SIM)_READY\s+http:\/\/127\.0\.0\.1:(\d+)\//);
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
