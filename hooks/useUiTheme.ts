"use client";

import { useEffect, useState } from "react";

export type UiTheme =
  | "purple"
  | "pink"
  | "gray"
  | "beige"
  | "sky"
  | "emerald"
  | "black"
  | "white";

const normalizeTheme = (value?: string | null): UiTheme => {
  switch (value) {
    case "purple":
    case "pink":
    case "gray":
    case "beige":
    case "sky":
    case "emerald":
    case "black":
    case "white":
      return value;
    default:
      return "white";
  }
};

export default function useUiTheme() {
  const [uiTheme, setUiTheme] = useState<UiTheme>(() => {
    if (typeof document === "undefined") return "white";
    return normalizeTheme(document.documentElement.dataset.uiTheme);
  });

  useEffect(() => {
    const el = document.documentElement;
    const observer = new MutationObserver((mutations) => {
      for (const mutation of mutations) {
        if (mutation.type === "attributes" && mutation.attributeName === "data-ui-theme") {
          setUiTheme(normalizeTheme(el.dataset.uiTheme));
        }
      }
    });

    observer.observe(el, { attributes: true });
    return () => observer.disconnect();
  }, []);

  return uiTheme;
}

