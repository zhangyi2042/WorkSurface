// components/MediaGenerator.tsx - 多媒体模块包装层
"use client";

import MultimediaStudio from "@/components/media-studio/MultimediaStudio";
import type { MultimediaStudioProps } from "@/components/media-studio/types";

export default function MediaGenerator(props: MultimediaStudioProps) {
  return <MultimediaStudio {...props} />;
}
