import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{js,ts,jsx,tsx,mdx}", "./components/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        ink: "#17212b",
        muted: "#6f7c86",
        line: "#e4e9ed",
        canvas: "#f7f9fa",
        teal: "#168f87",
      },
      boxShadow: {
        panel: "0 1px 2px rgba(23, 33, 43, 0.04), 0 6px 24px rgba(23, 33, 43, 0.04)",
      },
    },
  },
  plugins: [],
};

export default config;
