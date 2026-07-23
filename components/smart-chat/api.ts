const stripTrailingSlashes = (value: string) => String(value || "").replace(/\/+$/, "");

export const buildSmartChatApiConfig = (apiBase: string) => {
  const normalizedBase = stripTrailingSlashes(apiBase);
  return {
    apiBase: normalizedBase,
    chatApiBase: `${normalizedBase}/smart-chat`,
    exportApiBase: normalizedBase,
  };
};
