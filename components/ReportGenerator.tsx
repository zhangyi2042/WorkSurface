// components/ReportGenerator.tsx - 报告模块包装层
"use client";

import ReportStudio from "@/components/report-studio/ReportStudio";
import type { ReportStudioProps } from "@/components/report-studio/types";

export default function ReportGenerator(props: ReportStudioProps) {
  return <ReportStudio {...props} />;
}
