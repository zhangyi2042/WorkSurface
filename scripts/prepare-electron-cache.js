const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");

const projectRoot = path.resolve(__dirname, "..");
const packageJson = JSON.parse(fs.readFileSync(path.join(projectRoot, "package.json"), "utf8"));

const rawElectronVersion = String(packageJson.devDependencies?.electron || "").trim();
const electronVersion = rawElectronVersion.replace(/^[^\d]*/, "");
const normalizedVersion = electronVersion.startsWith("v") ? electronVersion : `v${electronVersion}`;
const fileName = `electron-${normalizedVersion}-win32-x64.zip`;
const downloadUrl = `https://github.com/electron/electron/releases/download/${normalizedVersion}/${fileName}`;

const desktopPath = path.join(os.homedir(), "Desktop", fileName);
const cacheRoot = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local"), "electron", "Cache");
const electronDistDir = path.join(projectRoot, "build", "electron-dist");

const parsedUrl = new URL(downloadUrl);
parsedUrl.search = "";
parsedUrl.hash = "";
parsedUrl.pathname = path.posix.dirname(parsedUrl.pathname);
const cacheDirectory = crypto.createHash("sha256").update(parsedUrl.toString()).digest("hex");
const targetDir = path.join(cacheRoot, cacheDirectory);
const targetPath = path.join(targetDir, fileName);
const distTargetPath = path.join(electronDistDir, fileName);

if (fs.existsSync(targetPath) && fs.existsSync(distTargetPath)) {
  console.log(`[Release] Electron archive already prepared.`);
  console.log(`[Release] Cache path: ${targetPath}`);
  console.log(`[Release] electronDist path: ${distTargetPath}`);
  process.exit(0);
}

if (!fs.existsSync(desktopPath)) {
  console.log(`[Release] Electron archive not found on desktop: ${desktopPath}`);
  console.log("[Release] Skip cache prepare step.");
  process.exit(0);
}

fs.mkdirSync(targetDir, { recursive: true });
fs.mkdirSync(electronDistDir, { recursive: true });
fs.copyFileSync(desktopPath, targetPath);
fs.copyFileSync(desktopPath, distTargetPath);

console.log(`[Release] Copied Electron archive from desktop: ${desktopPath}`);
console.log(`[Release] Electron cache path: ${targetPath}`);
console.log(`[Release] electronDist path: ${distTargetPath}`);
