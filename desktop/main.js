// Tally in its own window.
//
// This starts the same local service as ./dev.sh and shows the same pages, so there is
// no second interface to keep in step. It runs from a source checkout for now:
// docs/PLATFORMS.md lists what an installable app still needs.
const {app, BrowserWindow, dialog, session, shell} = require('electron');
const {spawn} = require('node:child_process');
const fs = require('node:fs');
const net = require('node:net');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
// Export choices and review times are kept per address, so the port should not change between runs.
const USUAL_PORT = 47825; // an ordinary number like 8000 is often taken
const START_TIMEOUT = 60_000; // the first start loads the model and Apple's text reader

let service = null;
let quitting = false;

function pythonPath() {
  const local = process.platform === 'win32' ? ['Scripts', 'python.exe'] : ['bin', 'python'];
  return process.env.TALLY_PYTHON || path.join(ROOT, '.venv', ...local);
}

function freePort(wanted) {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once('error', error => (wanted ? resolve(freePort(0)) : reject(error)));
    probe.listen(wanted, '127.0.0.1', () => {
      const {port} = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

function startService(port) {
  const python = pythonPath();
  if (!fs.existsSync(python)) throw new Error('Tally’s Python environment is missing. Run ./dev.sh --setup-only in the Tally folder, then open Tally again.');
  if (!fs.existsSync(path.join(ROOT, 'frontend', 'out', 'app.html'))) throw new Error('Tally’s pages have not been built. Run npm ci and npm run build in the frontend folder, then open Tally again.');
  service = spawn(python, ['-m', 'uvicorn', 'backend.app:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'], {
    cwd: ROOT, stdio: ['ignore', 'inherit', 'inherit'], windowsHide: true,
  });
  return new Promise((_, reject) => {
    service.once('error', reject);
    service.once('exit', code => reject(new Error(`Tally’s local service stopped (code ${code}).`)));
  });
}

async function answering(origin) {
  const deadline = Date.now() + START_TIMEOUT;
  while (Date.now() < deadline && !quitting) {
    try {
      if ((await fetch(`${origin}/api/health`)).ok) return;
    } catch { /* not up yet */ }
    await new Promise(resolve => { setTimeout(resolve, 150); });
  }
  throw new Error('Tally’s local service did not start in time.');
}

function openOutside(url) {
  if (/^(https|mailto):/.test(url)) shell.openExternal(url);
}

function openWindow(origin) {
  const window = new BrowserWindow({
    width: 1280, height: 880, minWidth: 380, minHeight: 560, backgroundColor: '#ffffff', title: 'Tally',
    webPreferences: {contextIsolation: true, sandbox: true, nodeIntegration: false},
  });
  // The window only ever shows Tally. Everything else opens in the usual browser.
  window.webContents.setWindowOpenHandler(({url}) => { openOutside(url); return {action: 'deny'}; });
  window.webContents.on('will-navigate', (event, url) => {
    const target = new URL(url);
    if (target.origin !== origin) {
      event.preventDefault();
      openOutside(url);
    } else if (target.pathname === '/' && !target.hash) { // the logo leads to the website's front page
      event.preventDefault();
      window.loadURL(`${origin}/app`);
    }
  });
  window.loadURL(`${origin}/app`);
}

function stopService() {
  quitting = true;
  service?.kill();
}

async function start() {
  // Copy rows needs the clipboard. Nothing else in Tally asks for a permission.
  session.defaultSession.setPermissionRequestHandler((_, permission, allow) => allow(permission === 'clipboard-sanitized-write'));
  const port = await freePort(USUAL_PORT);
  const origin = `http://127.0.0.1:${port}`;
  const stopped = startService(port);
  await Promise.race([answering(origin), stopped]);
  openWindow(origin);
  app.on('activate', () => { if (!BrowserWindow.getAllWindows().length) openWindow(origin); });
  await stopped;
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    const [window] = BrowserWindow.getAllWindows();
    if (window?.isMinimized()) window.restore();
    window?.focus();
  });
  app.on('window-all-closed', () => { if (process.platform !== 'darwin') app.quit(); });
  app.on('before-quit', stopService);
  app.whenReady().then(start).catch(error => {
    if (quitting) return;
    dialog.showErrorBox('Tally could not start', error.message);
    app.exit(1);
  });
  // Covers app.exit above, which skips before-quit.
  process.on('exit', stopService);
}
