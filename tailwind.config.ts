import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      animation: {
        'progress-indeterminate': 'progress-indeterminate 1.5s ease-in-out infinite',
      },
      keyframes: {
        'progress-indeterminate': {
          '0%': { 
            transform: 'translateX(-150%)'  // 从更左侧开始
          },
          '100%': { 
            transform: 'translateX(500%)'   // 移动到更右侧，确保完全覆盖
          },
        },
      },
    },
  },
  plugins: [],
};
export default config;
