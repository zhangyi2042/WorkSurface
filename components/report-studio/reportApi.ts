import type { GalleryAssetItem, ReportSectionTemplate, WorkspaceSummary } from "./types";

const readJsonSafely = async (response: Response) => {
  try {
    return await response.json();
  } catch {
    return null;
  }
};

const ensureOk = async (response: Response) => {
  if (response.ok) return response;
  const error = await readJsonSafely(response);
  throw new Error(error?.detail || error?.message || `HTTP ${response.status}`);
};

export async function fetchReportTemplates(apiBase: string): Promise<ReportSectionTemplate[]> {
  const response = await ensureOk(await fetch(`${apiBase}/report-studio/templates`));
  const payload = await response.json();
  return Array.isArray(payload.sections) ? payload.sections : [];
}

export async function saveReportTemplates(
  apiBase: string,
  sections: ReportSectionTemplate[]
): Promise<ReportSectionTemplate[]> {
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/templates`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sections }),
    })
  );
  const payload = await response.json();
  return Array.isArray(payload.sections) ? payload.sections : [];
}

export async function createWorkspace(
  apiBase: string,
  reportTitle: string,
  outputDir: string
): Promise<WorkspaceSummary> {
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/workspaces`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ report_title: reportTitle, output_dir: outputDir }),
    })
  );
  return response.json();
}

export async function listWorkspaces(apiBase: string): Promise<WorkspaceSummary[]> {
  const response = await ensureOk(await fetch(`${apiBase}/report-studio/workspaces`));
  const payload = await response.json();
  return Array.isArray(payload.items) ? payload.items : [];
}

export async function getWorkspace(apiBase: string, workspaceId: string): Promise<WorkspaceSummary> {
  const response = await ensureOk(await fetch(`${apiBase}/report-studio/workspaces/${workspaceId}`));
  return response.json();
}

export async function deleteWorkspace(apiBase: string, workspaceId: string): Promise<void> {
  await ensureOk(
    await fetch(`${apiBase}/report-studio/workspaces/${workspaceId}`, {
      method: "DELETE",
    })
  );
}

export async function uploadDataFile(
  apiBase: string,
  workspaceId: string,
  file: File
): Promise<WorkspaceSummary> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/workspaces/${workspaceId}/data-file`, {
      method: "POST",
      body: formData,
    })
  );
  return response.json();
}

export async function uploadQuestionnaires(
  apiBase: string,
  workspaceId: string,
  files: File[]
): Promise<WorkspaceSummary> {
  const formData = new FormData();
  files.forEach((file) => formData.append("files", file));
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/workspaces/${workspaceId}/questionnaires`, {
      method: "POST",
      body: formData,
    })
  );
  return response.json();
}

export async function uploadReportAsset(
  apiBase: string,
  workspaceId: string,
  assetType: "cover" | "background",
  file: File
): Promise<WorkspaceSummary> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/workspaces/${workspaceId}/assets/${assetType}`, {
      method: "POST",
      body: formData,
    })
  );
  return response.json();
}

export async function listGalleryAssets(
  apiBase: string,
  assetType: "cover" | "background"
): Promise<GalleryAssetItem[]> {
  const response = await ensureOk(await fetch(`${apiBase}/report-studio/galleries/${assetType}`));
  const payload = await response.json();
  return Array.isArray(payload.items) ? payload.items : [];
}

export async function addGalleryAssets(
  apiBase: string,
  assetType: "cover" | "background",
  files: File[]
): Promise<GalleryAssetItem[]> {
  const formData = new FormData();
  files.forEach((file) => formData.append("files", file));
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/galleries/${assetType}`, {
      method: "POST",
      body: formData,
    })
  );
  const payload = await response.json();
  return Array.isArray(payload.items) ? payload.items : [];
}

export async function deleteGalleryAsset(
  apiBase: string,
  assetType: "cover" | "background",
  storedName: string
): Promise<GalleryAssetItem[]> {
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/galleries/${assetType}/${encodeURIComponent(storedName)}`, {
      method: "DELETE",
    })
  );
  const payload = await response.json();
  return Array.isArray(payload.items) ? payload.items : [];
}

export async function selectGalleryAsset(
  apiBase: string,
  workspaceId: string,
  assetType: "cover" | "background",
  storedName: string
): Promise<WorkspaceSummary> {
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/workspaces/${workspaceId}/assets/${assetType}/select`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stored_name: storedName }),
    })
  );
  return response.json();
}

export async function removeReportAsset(
  apiBase: string,
  workspaceId: string,
  assetType: "cover" | "background"
): Promise<WorkspaceSummary> {
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/workspaces/${workspaceId}/assets/${assetType}`, {
      method: "DELETE",
    })
  );
  return response.json();
}

export async function saveSectionContent(
  apiBase: string,
  workspaceId: string,
  sectionId: string,
  content: string
) {
  const response = await ensureOk(
    await fetch(`${apiBase}/report-studio/workspaces/${workspaceId}/sections/${sectionId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
    })
  );
  return response.json();
}
