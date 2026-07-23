const { spawn } = require("child_process");
const fs = require("fs/promises");
const path = require("path");

const projectRoot = process.cwd();
const stagingOutputDir = path.join(projectRoot, "release-stage");
const finalOutputDir = path.join(projectRoot, "release");
const prepackagedDir = path.join(stagingOutputDir, "win-unpacked");

function run(command, args) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd: projectRoot,
      stdio: "inherit",
      shell: true,
      env: process.env,
    });

    child.on("exit", (code) => {
      if (code === 0) {
        resolve();
        return;
      }

      reject(new Error(`${command} ${args.join(" ")} failed with exit code ${code ?? "unknown"}`));
    });

    child.on("error", reject);
  });
}

async function ensureCleanDir(dirPath) {
  await fs.rm(dirPath, { recursive: true, force: true });
  await fs.mkdir(dirPath, { recursive: true });
}

async function main() {
  await ensureCleanDir(stagingOutputDir);
  await fs.mkdir(finalOutputDir, { recursive: true });

  try {
    await run("npx", [
      "electron-builder",
      "--dir",
      "--x64",
      `--config.directories.output=${stagingOutputDir}`,
    ]);

    await run("node", [
      "scripts/verify-packaged-backend.js",
      prepackagedDir,
    ]);

    await run("npx", [
      "electron-builder",
      "--prepackaged",
      prepackagedDir,
      "--win",
      "nsis",
      "--x64",
      `--config.directories.output=${finalOutputDir}`,
    ]);
  } finally {
    await ensureCleanDir(stagingOutputDir);
  }
}

main().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
});
