"use client";

import StampStudio from "@/components/stamp-studio/StampStudio";
import type { StampStudioProps } from "@/components/stamp-studio/StampStudio";

export default function StampGenerator(props: StampStudioProps) {
  return <StampStudio {...props} />;
}

