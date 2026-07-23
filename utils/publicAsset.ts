"use client";

export function getPublicAssetPath(assetPath: string): string {
  const normalizedPath = String(assetPath || "").trim().replace(/^\.?\/*/, "");
  if (!normalizedPath) return "";

  if (typeof window !== "undefined" && window.location.protocol === "file:") {
    return `./${normalizedPath}`;
  }

  return `/${normalizedPath}`;
}
