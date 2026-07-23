const { spawn } = require("child_process");
const path = require("path");

const { getFrontendBuildEnv, loadReleaseManifest } = require("../electron/release-config");

const projectRoot = path.join(__dirname, "..");

async function main() {
  const manifest = loadReleaseManifest();
  const env = {
    ...process.env,
    ...getFrontendBuildEnv(manifest),
  };

  await new Promise((resolve, reject) => {
    const child = spawn("npx", ["next", "build"], {
      cwd: projectRoot,
      stdio: "inherit",
      shell: true,
      env,
    });

    child.on("exit", (code) => {
      if (code === 0) {
        resolve();
        return;
      }
      reject(new Error(`next build failed with exit code ${code ?? "unknown"}`));
    });

    child.on("error", reject);
  });
}

main().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
});
