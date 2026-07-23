const fs = require("fs");
const path = require("path");

const projectRoot = path.resolve(__dirname, "..");
const dependencyDir = path.join(projectRoot, "build", "dependencies");
const candidates = [
  path.join(dependencyDir, "LibreOffice_x64.msi"),
  path.join(dependencyDir, "LibreOffice_x64.exe"),
];

const found = candidates.find((filePath) => fs.existsSync(filePath));

if (!found) {
  console.error("[Release] Missing LibreOffice installer.");
  console.error("[Release] Place one of the following files before running electron:build:");
  for (const filePath of candidates) {
    console.error(`  - ${filePath}`);
  }
  process.exit(1);
}

console.log(`[Release] LibreOffice installer verified: ${found}`);
