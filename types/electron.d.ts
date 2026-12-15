// types/electron.d.ts - Electron API 类型声明

export {};

declare global {
  interface FileInfo {
    name: string;
    path: string;
    relativePath?: string;
    isDirectory: boolean;
    size?: number;
    modifiedTime?: string;
    childCount?: number;
    hasDetails?: boolean;
  }

  interface Window {
    electronAPI?: {
      minimize: () => void;
      maximize: () => void;
      close: () => void;
      selectFolder: (type: string) => Promise<string | null>;
      pickUploadSources: () => Promise<Array<{
        name: string;
        path: string;
        relativePath?: string;
        size?: number;
        lastModified?: number;
        dataBase64: string;
      }>>;
      readDirectory: (path: string, options?: { includeDetails?: boolean }) => Promise<FileInfo[]>;
      openFile: (filePath: string) => Promise<boolean>;
      openUploadedFile: (storedName: string) => Promise<boolean>;
      openExternal: (url: string) => Promise<boolean>;
      saveFileAs: (
        sourcePath: string,
        defaultFileName?: string
      ) => Promise<{ success: boolean; cancelled?: boolean; filePath?: string; error?: string }>;
      saveUploadedFileAs: (
        storedName: string,
        defaultFileName?: string
      ) => Promise<{ success: boolean; cancelled?: boolean; filePath?: string; error?: string }>;
      getFileSize: (filePath: string) => Promise<number | null>;
      saveMediaFromUrl: (
        url: string,
        defaultFileName?: string,
        sourcePath?: string
      ) => Promise<{ success: boolean; cancelled?: boolean; filePath?: string; error?: string }>;
      startDrag: (filePath: string) => void;
      moveFile: (
        sourcePath: string,
        targetDir: string
      ) => Promise<{ success: boolean; newPath?: string; error?: string }>;
      fetchVllmModels: (
        vllmUrl: string
      ) => Promise<{ data?: Array<{ id?: string; object?: string; owned_by?: string }> }>;
      getAppVersion: () => Promise<{ success: boolean; version?: string; error?: string }>;
      saveSettings: (settings: any) => Promise<{ success: boolean; error?: string }>;
      loadSettings: () => Promise<any>;
      saveAppState: (namespace: string, state: any) => Promise<{ success: boolean; error?: string }>;
      loadAppState: (namespace?: string) => Promise<any>;
      onBackendStatus: (callback: (data: { running: boolean; message: string }) => void) => () => void;
    };
  }
}
