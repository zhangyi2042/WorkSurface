const fs = require("fs");
const path = require("path");

const { loadReleaseManifest } = require("../electron/release-config");

const projectRoot = path.join(__dirname, "..");
const packageJsonPath = path.join(projectRoot, "package.json");

function fail(message) {
  throw new Error(`[Release Verify] ${message}`);
}

function main() {
  const manifest = loadReleaseManifest();
  const packageJson = JSON.parse(fs.readFileSync(packageJsonPath, "utf-8"));
  const buildConfig = packageJson.build || {};
  const files = Array.isArray(buildConfig.files) ? buildConfig.files : [];
  const extraResources = Array.isArray(buildConfig.extraResources) ? buildConfig.extraResources : [];

  if (!files.includes("release-manifest.json")) {
    fail('`build.files` 必须包含 `release-manifest.json`');
  }

  const runtime = manifest.runtime || {};
  const requiredRuntimeKeys = [
    "apiBaseUrl",
    "backendHost",
    "backendPort",
    "vllmUrl",
    "model",
    "comfyuiUrl",
  ];

  for (const key of requiredRuntimeKeys) {
    const value = runtime[key];
    if (value === undefined || value === null || value === "") {
      fail(`release-manifest.json 缺少 runtime.${key}`);
    }
  }

  for (const item of manifest.packaging?.requiredExtraResources || []) {
    const absoluteSource = path.join(projectRoot, item.from);
    if (!fs.existsSync(absoluteSource)) {
      fail(`声明的打包资源不存在: ${item.from}`);
    }

    const matched = extraResources.some((resource) => resource.from === item.from && resource.to === item.to);
    if (!matched) {
      fail(`package.json 未包含 extraResources 映射: ${item.from} -> ${item.to}`);
    }
  }

  console.log("[Release Verify] release-manifest.json 与 package.json 已对齐");
}

try {
  main();
} catch (error) {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
}
