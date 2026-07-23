const fs = require("fs/promises");
const path = require("path");

const OUTPUT_DIRS = [
  path.join(process.cwd(), "release"),
  path.join(process.cwd(), "release-stage"),
];
const RETRY_DELAYS_MS = [0, 250, 750, 1500];

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function removeWithRetry(filePath) {
  let lastError = null;

  for (const delay of RETRY_DELAYS_MS) {
    if (delay > 0) {
      await sleep(delay);
    }

    try {
      await fs.rm(filePath, { recursive: true, force: true });
      return;
    } catch (error) {
      lastError = error;
    }
  }

  if (lastError) {
    throw lastError;
  }
}

async function cleanDirectoryContents(dirPath) {
  let entries;
  try {
    entries = await fs.readdir(dirPath, { withFileTypes: true });
  } catch (error) {
    if (error && error.code === "ENOENT") {
      return;
    }
    throw error;
  }

  for (const entry of entries) {
    const targetPath = path.join(dirPath, entry.name);
    await removeWithRetry(targetPath);
    console.log(`cleaned ${path.relative(process.cwd(), targetPath)}`);
  }
}

async function main() {
  try {
    for (const dirPath of OUTPUT_DIRS) {
      await cleanDirectoryContents(dirPath);
    }
  } catch (error) {
    console.error("Failed to clean release output directories before packaging.");
    console.error(error instanceof Error ? error.message : String(error));
    process.exit(1);
  }
}

main();
