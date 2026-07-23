const fs = require("fs");
const fsp = require("fs/promises");
const http = require("http");
const os = require("os");
const path = require("path");
const { spawn } = require("child_process");

const { loadReleaseManifest } = require("../electron/release-config");

const projectRoot = path.join(__dirname, "..");

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function httpGetJson(url) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, (res) => {
      let data = "";
      res.setEncoding("utf8");
      res.on("data", (chunk) => {
        data += chunk;
      });
      res.on("end", () => {
        try {
          const payload = JSON.parse(data || "{}");
          resolve({ statusCode: res.statusCode || 0, payload });
        } catch (error) {
          reject(new Error(`接口返回非 JSON: ${url}`));
        }
      });
    });

    req.on("error", reject);
    req.setTimeout(2000, () => {
      req.destroy(new Error(`请求超时: ${url}`));
    });
  });
}

async function waitForBackend(port, timeoutMs) {
  const start = Date.now();
  const healthUrl = `http://127.0.0.1:${port}/health`;

  while (Date.now() - start < timeoutMs) {
    try {
      const result = await httpGetJson(healthUrl);
      if (result.statusCode === 200 && result.payload?.status === "ok") {
        return result.payload;
      }
    } catch {
      // Ignore warm-up errors until timeout.
    }
    await delay(1000);
  }

  throw new Error(`等待打包后端启动超时: ${healthUrl}`);
}

async function main() {
  const prepackagedDir = process.argv[2] || path.join(projectRoot, "release-stage", "win-unpacked");
  const manifest = loadReleaseManifest();
  const resourcesDir = path.join(prepackagedDir, "resources");
  const backendExe = path.join(resourcesDir, "backend", "WorkSurfaceBackend.exe");
  const backendResourcesDir = path.join(resourcesDir, "backend-resources");
  const backendDataDir = await fsp.mkdtemp(path.join(os.tmpdir(), "worksurface-backend-smoke-"));
  const verificationPort = Number(manifest.verification?.packagedBackendPort || 18080);

  if (!fs.existsSync(backendExe)) {
    throw new Error(`未找到打包后的后端程序: ${backendExe}`);
  }

  for (const item of manifest.packaging?.requiredExtraResources || []) {
    const targetPath = path.join(resourcesDir, item.to);
    if (!fs.existsSync(targetPath)) {
      throw new Error(`打包产物缺少资源: ${item.to}`);
    }
  }

  let backendProcess = null;
  let stderrLog = "";
  try {
    backendProcess = spawn(backendExe, [], {
      cwd: path.dirname(backendExe),
      stdio: ["ignore", "pipe", "pipe"],
      env: {
        ...process.env,
        PYTHONUNBUFFERED: "1",
        WORKSURFACE_BACKEND_HOST: manifest.runtime.backendHost,
        WORKSURFACE_BACKEND_PORT: String(verificationPort),
        WORKSURFACE_DATA_DIR: backendDataDir,
        WORKSURFACE_RESOURCES_DIR: backendResourcesDir,
        VLLM_URL: manifest.runtime.vllmUrl,
        VLLM_MODEL: manifest.runtime.model,
      },
    });

    backendProcess.stderr.on("data", (chunk) => {
      stderrLog += chunk.toString();
    });

    const healthPayload = await waitForBackend(verificationPort, 20000);
    if (healthPayload.vllm_url !== manifest.runtime.vllmUrl) {
      throw new Error(`后端健康检查中的 vllm_url 不匹配: ${healthPayload.vllm_url}`);
    }
    if (healthPayload.selected_model !== manifest.runtime.model) {
      throw new Error(`后端健康检查中的 selected_model 不匹配: ${healthPayload.selected_model}`);
    }

    const templatesResult = await httpGetJson(`http://127.0.0.1:${verificationPort}/report-studio/templates`);
    const templateSections = Array.isArray(templatesResult.payload)
      ? templatesResult.payload
      : templatesResult.payload?.sections;
    if (
      templatesResult.statusCode !== 200 ||
      !Array.isArray(templateSections) ||
      templateSections.length < manifest.verification.requiredTemplateCount
    ) {
      throw new Error(
        `报告模板读取校验失败: status=${templatesResult.statusCode}, payload=${JSON.stringify(templatesResult.payload)}`
      );
    }

    for (const assetType of manifest.verification.requiredGalleryAssetTypes || []) {
      const galleryResult = await httpGetJson(`http://127.0.0.1:${verificationPort}/report-studio/galleries/${assetType}`);
      const items = galleryResult.payload?.items;
      if (galleryResult.statusCode !== 200 || !Array.isArray(items) || items.length === 0) {
        throw new Error(`报告图库校验失败: ${assetType}`);
      }
    }

    console.log("[Release Verify] 打包后端健康检查、模板与图库校验通过");
  } catch (error) {
    const errorMessage = error instanceof Error ? error.message : String(error);
    throw new Error(stderrLog ? `${errorMessage}\n${stderrLog.trim()}` : errorMessage);
  } finally {
    if (backendProcess && !backendProcess.killed) {
      backendProcess.kill();
      await delay(1000);
    }
    await fsp.rm(backendDataDir, { recursive: true, force: true });
  }
}

main().catch((error) => {
  console.error(error instanceof Error ? error.message : String(error));
  process.exit(1);
});
