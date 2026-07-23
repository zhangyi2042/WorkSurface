import manifest from "../release-manifest.json";

type ReleaseManifest = {
  runtime: {
    apiBaseUrl: string;
    backendHost: string;
    backendPort: number;
    vllmUrl: string;
    legacyVllmUrl?: string;
    model: string;
    comfyuiUrl: string;
  };
  packaging: {
    requiredExtraResources: Array<{
      from: string;
      to: string;
    }>;
  };
  verification: {
    packagedBackendPort: number;
    requiredTemplateCount: number;
    requiredGalleryAssetTypes: string[];
  };
};

export const RELEASE_MANIFEST = manifest as ReleaseManifest;
export const RELEASE_RUNTIME = RELEASE_MANIFEST.runtime;
