/** 印章 SVG → PNG 导出/缩略图工具（圆形与圆角方形页面共用） */

export type StampStatusUpdate = (status: {
  statusText: string;
  wordCount: number;
  charCount: number;
  progress: number;
  isIndeterminate: boolean;
}) => void;

const sanitizeFilename = (value: string) => value.replace(/[\\/:*?"<>|]/g, "").trim();

/** 克隆 SVG 并内联主题变量，得到可独立渲染的 SVG 文本 */
export const serializeSvgForExport = (
  svg: SVGSVGElement,
  options?: {
    transparentBackground?: boolean;
  },
) => {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  const computed = getComputedStyle(document.documentElement);
  const ink = computed.getPropertyValue("--stamp-ink").trim();
  const paper = computed.getPropertyValue("--stamp-paper").trim();
  const font = computed.getPropertyValue("--stamp-font").trim();
  const textFont = computed.getPropertyValue("--stamp-text-font").trim();
  const digitFont = computed.getPropertyValue("--stamp-digit-font").trim();

  const existingStyle = clone.getAttribute("style") || "";
  const inlineVars = `--stamp-ink:${ink || "rgb(232 58 58)"};--stamp-paper:${paper || "rgb(247 247 247)"};--stamp-font:${font || "serif"};--stamp-text-font:${textFont || "serif"};--stamp-digit-font:${digitFont || "sans-serif"};`;
  clone.setAttribute("style", `${existingStyle}${existingStyle ? ";" : ""}${inlineVars}`);
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("xmlns:xlink", "http://www.w3.org/1999/xlink");

  if (options?.transparentBackground) {
    const bg = clone.querySelector('[data-stamp-export-bg="true"]');
    bg?.parentNode?.removeChild(bg);
  }

  return new XMLSerializer().serializeToString(clone);
};

/** SVG 元素绘制到最长边为 size 的透明画布，保留原始宽高比并返回 PNG Blob */
const renderSvgToPngBlob = (svg: SVGSVGElement, size: number) => {
  const svgText = serializeSvgForExport(svg, { transparentBackground: true });
  const svgBlob = new Blob([svgText], { type: "image/svg+xml;charset=utf-8" });
  const svgUrl = URL.createObjectURL(svgBlob);

  const img = new Image();
  const result = new Promise<Blob | null>((resolve) => {
    img.onload = () => {
      const canvas = document.createElement("canvas");
      const viewBox = svg.viewBox.baseVal;
      const sourceWidth = viewBox.width || img.naturalWidth || size;
      const sourceHeight = viewBox.height || img.naturalHeight || size;
      const scale = Math.min(size / sourceWidth, size / sourceHeight);
      canvas.width = Math.max(1, Math.round(sourceWidth * scale));
      canvas.height = Math.max(1, Math.round(sourceHeight * scale));
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        URL.revokeObjectURL(svgUrl);
        resolve(null);
        return;
      }

      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

      canvas.toBlob((blob) => {
        URL.revokeObjectURL(svgUrl);
        resolve(blob);
      }, "image/png");
    };
    img.onerror = () => {
      URL.revokeObjectURL(svgUrl);
      resolve(null);
    };
    img.src = svgUrl;
  });

  return result;
};

/** 导出当前印章为透明底 PNG 并触发下载 */
export const exportSvgElementAsPng = async (
  svg: SVGSVGElement,
  filename: string,
  size: number,
  onStatus?: StampStatusUpdate,
  pendingText = "正在导出 PNG…",
) => {
  onStatus?.({
    statusText: pendingText,
    wordCount: 0,
    charCount: 0,
    progress: 20,
    isIndeterminate: true,
  });

  const result = await renderSvgToPngBlob(svg, size);

  if (!result) {
    onStatus?.({
      statusText: "PNG 导出失败",
      wordCount: 0,
      charCount: 0,
      progress: 100,
      isIndeterminate: false,
    });
    return;
  }

  const url = URL.createObjectURL(result);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${sanitizeFilename(filename) || "印章"}.png`;
  document.body.appendChild(a);
  a.click();
  URL.revokeObjectURL(url);
  document.body.removeChild(a);

  onStatus?.({
    statusText: "PNG 已导出",
    wordCount: 0,
    charCount: 0,
    progress: 100,
    isIndeterminate: false,
  });
};

/** 渲染 380×380 透明底 PNG 缩略图（dataURL），失败返回 null */
export const renderPngThumbnail = async (svg: SVGSVGElement): Promise<string | null> => {
  const blob = await renderSvgToPngBlob(svg, 380);
  if (!blob) return null;

  return new Promise<string | null>((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => resolve(null);
    reader.readAsDataURL(blob);
  });
};