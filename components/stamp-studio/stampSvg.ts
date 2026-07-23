export type StampShape = "circle" | "square" | "oval";
export type StampKind = "official" | "finance" | "contract" | "acceptance";

export type StampCenterMark = "star" | "none";

export interface StampSpec {
  shape: StampShape;
  kind: StampKind;
  companyName: string;
  taxNumber: string;
  stampNumber: string;
  centerMark: StampCenterMark;
  distressed: boolean;
}

export const STAMP_KIND_LABEL: Record<StampKind, string> = {
  official: "公章",
  finance: "财务章",
  contract: "合同章",
  acceptance: "验收章",
};

export const STAMP_KIND_DEFAULT_FOOTER_TEXT: Record<StampKind, string> = {
  official: "123456",
  finance: "123456",
  contract: "123456",
  acceptance: "123456",
};

export const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

export const starPolygonPoints = ({
  cx,
  cy,
  outerR,
  innerR,
  points,
  rotateDeg = -90,
}: {
  cx: number;
  cy: number;
  outerR: number;
  innerR: number;
  points: number;
  rotateDeg?: number;
}) => {
  const total = points * 2;
  const rotate = (rotateDeg * Math.PI) / 180;
  const items: string[] = [];
  for (let i = 0; i < total; i += 1) {
    const r = i % 2 === 0 ? outerR : innerR;
    const angle = rotate + (i * Math.PI) / points;
    const x = cx + Math.cos(angle) * r;
    const y = cy + Math.sin(angle) * r;
    items.push(`${x.toFixed(2)},${y.toFixed(2)}`);
  }
  return items.join(" ");
};

export const buildArcPath = ({
  cx,
  cy,
  r,
  startDeg,
  endDeg,
}: {
  cx: number;
  cy: number;
  r: number;
  startDeg: number;
  endDeg: number;
}) => {
  const start = ((startDeg - 90) * Math.PI) / 180;
  const end = ((endDeg - 90) * Math.PI) / 180;
  const x1 = cx + r * Math.cos(start);
  const y1 = cy + r * Math.sin(start);
  const x2 = cx + r * Math.cos(end);
  const y2 = cy + r * Math.sin(end);
  const largeArc = Math.abs(endDeg - startDeg) > 180 ? 1 : 0;
  const sweep = endDeg > startDeg ? 1 : 0;
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${r.toFixed(2)} ${r.toFixed(2)} 0 ${largeArc} ${sweep} ${x2.toFixed(2)} ${y2.toFixed(2)}`;
};

export const buildEllipseArcPath = ({
  cx,
  cy,
  rx,
  ry,
  startDeg,
  endDeg,
}: {
  cx: number;
  cy: number;
  rx: number;
  ry: number;
  startDeg: number;
  endDeg: number;
}) => {
  const start = ((startDeg - 90) * Math.PI) / 180;
  const end = ((endDeg - 90) * Math.PI) / 180;
  const x1 = cx + rx * Math.cos(start);
  const y1 = cy + ry * Math.sin(start);
  const x2 = cx + rx * Math.cos(end);
  const y2 = cy + ry * Math.sin(end);
  const largeArc = Math.abs(endDeg - startDeg) > 180 ? 1 : 0;
  const sweep = endDeg > startDeg ? 1 : 0;
  return `M ${x1.toFixed(2)} ${y1.toFixed(2)} A ${rx.toFixed(2)} ${ry.toFixed(2)} 0 ${largeArc} ${sweep} ${x2.toFixed(2)} ${y2.toFixed(2)}`;
};
