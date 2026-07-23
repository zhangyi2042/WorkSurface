const fs = require("fs");
const path = require("path");

const DEFAULT_RELEASE_MANIFEST = {
  runtime: {
    apiBaseUrl: "http://127.0.0.1:728",
    backendHost: "127.0.0.1",
    backendPort: 728,
    vllmUrl: "http://192.168.78.125:8000/v1",
    legacyVllmUrl: "http://192.168.78.125:8000/v1",
    model: "qwen3.6-27b",
    comfyuiUrl: "http://127.0.0.1:8189",
  },
  packaging: {
    requiredExtraResources: [],
  },
  verification: {
    packagedBackendPort: 18080,
    requiredTemplateCount: 1,
    requiredGalleryAssetTypes: ["cover", "background"],
  },
};

function resolveManifestCandidates() {
  return [
    path.join(__dirname, "../release-manifest.json"),
    path.join(process.cwd(), "release-manifest.json"),
  ];
}

function loadReleaseManifest() {
  for (const candidate of resolveManifestCandidates()) {
    try {
      if (!fs.existsSync(candidate)) {
        continue;
      }
      const raw = fs.readFileSync(candidate, "utf-8");
      const parsed = JSON.parse(raw);
      return {
        ...DEFAULT_RELEASE_MANIFEST,
        ...parsed,
        runtime: {
          ...DEFAULT_RELEASE_MANIFEST.runtime,
          ...(parsed.runtime || {}),
        },
        packaging: {
          ...DEFAULT_RELEASE_MANIFEST.packaging,
          ...(parsed.packaging || {}),
        },
        verification: {
          ...DEFAULT_RELEASE_MANIFEST.verification,
          ...(parsed.verification || {}),
        },
      };
    } catch (error) {
      throw new Error(`读取 release-manifest.json 失败: ${error.message || error}`);
    }
  }

  return DEFAULT_RELEASE_MANIFEST;
}

function getFrontendBuildEnv(manifest = loadReleaseManifest()) {
  return {
    NEXT_PUBLIC_API_URL: manifest.runtime.apiBaseUrl,
    NEXT_PUBLIC_VLLM_URL: manifest.runtime.vllmUrl,
    NEXT_PUBLIC_LM_STUDIO_URL: manifest.runtime.legacyVllmUrl || manifest.runtime.vllmUrl,
    NEXT_PUBLIC_COMFYUI_URL: manifest.runtime.comfyuiUrl,
  };
}

module.exports = {
  DEFAULT_RELEASE_MANIFEST,
  getFrontendBuildEnv,
  loadReleaseManifest,
};
