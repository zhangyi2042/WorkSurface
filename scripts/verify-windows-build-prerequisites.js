const fs = require("fs");
const os = require("os");
const path = require("path");

if (process.platform !== "win32") {
  process.exit(0);
}

const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "worksurface-symlink-check-"));
const targetPath = path.join(tempRoot, "target.txt");
const linkPath = path.join(tempRoot, "link.txt");

try {
  fs.writeFileSync(targetPath, "ok");
  fs.symlinkSync(targetPath, linkPath);
  console.log("[Release] Symlink privilege verified for electron-builder.");
} catch (error) {
  const message = error instanceof Error ? error.message : String(error);
  console.error("[Release] Missing symbolic link privilege required by electron-builder.");
  console.error("[Release] Enable Windows Developer Mode or rerun the build from an elevated PowerShell window.");
  console.error(`[Release] Underlying error: ${message}`);
  process.exitCode = 1;
} finally {
  try {
    fs.rmSync(tempRoot, { recursive: true, force: true });
  } catch {
    // ignore cleanup failure
  }
}
