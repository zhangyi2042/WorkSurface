const fs = require("fs");
const os = require("os");
const path = require("path");

const projectRoot = path.resolve(__dirname, "..");
const dependencyDir = path.join(projectRoot, "build", "dependencies");
const desktopDir = path.join(os.homedir(), "Desktop");

const fileNames = [
  "LibreOffice_x64.msi",
  "LibreOffice_x64.exe",
];

fs.mkdirSync(dependencyDir, { recursive: true });

for (const fileName of fileNames) {
  const sourcePath = path.join(desktopDir, fileName);
  const targetPath = path.join(dependencyDir, fileName);

  if (!fs.existsSync(sourcePath)) {
    continue;
  }

  fs.copyFileSync(sourcePath, targetPath);
  console.log(`[Release] Copied LibreOffice installer from desktop: ${sourcePath}`);
  console.log(`[Release] Target path: ${targetPath}`);
  process.exit(0);
}

console.log("[Release] No LibreOffice installer found on desktop, skip copy step.");
