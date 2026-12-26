import type { Config } from "tailwindcss";
import plugin from "tailwindcss/plugin";

// Semantic names for the tokens defined in app/globals.css.
const token = (name: string) => `var(--${name})`;

const config: Config = {
  content: ["./app/**/*.{js,ts,jsx,tsx,mdx}", "./components/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        canvas: token("canvas"),
        surface: token("surface"),
        raised: token("raised"),
        lifted: token("lifted"),
        sunken: token("sunken"),
        hover: token("hover"),
        selected: token("selected"),
        track: token("track"),
        line: { DEFAULT: token("line"), strong: token("line-strong") },
        ink: { DEFAULT: token("ink"), 2: token("ink-2"), 3: token("ink-3") },
        accent: { DEFAULT: token("accent"), hover: token("accent-hover"), ink: token("accent-ink"), soft: token("accent-soft") },
        "on-accent": token("on-accent"),
        focus: token("focus"),
        pass: { DEFAULT: token("pass"), soft: token("pass-soft"), line: token("pass-line") },
        fail: { DEFAULT: token("fail"), soft: token("fail-soft"), line: token("fail-line") },
        unsure: { DEFAULT: token("unsure"), soft: token("unsure-soft"), line: token("unsure-line") },
        fault: { DEFAULT: token("fault"), soft: token("fault-soft"), line: token("fault-line") },
      },
      fontSize: {
        "2xs": ["11px", "16px"],
        xs: ["12px", "18px"],
        sm: ["13px", "20px"],
        base: ["14px", "22px"],
        md: ["15px", "22px"],
        lg: ["16px", "24px"],
        xl: ["20px", "28px"],
        "2xl": ["26px", "32px"],
        display: ["64px", "66px"],
        "display-sm": ["42px", "46px"],
      },
      spacing: { gutter: token("gutter") },
      maxWidth: { work: token("work") },
      boxShadow: { raised: token("shadow-raised"), sheet: token("shadow-sheet"), float: token("shadow-float") },
      // Every animation starts from a hidden state and ends at the default, so content is visible without it.
      keyframes: {
        reveal: { from: { opacity: "0", transform: "translateX(12px)" } },
        settle: { from: { opacity: "0", transform: "translateY(6px)" } },
        fade: { from: { opacity: "0" } },
        stamp: { from: { opacity: "0", transform: "scale(0.6)" } },
        "from-left": { from: { opacity: "0", transform: "translateX(-20px)" } },
        "from-right": { from: { opacity: "0", transform: "translateX(20px)" } },
      },
      animation: {
        reveal: "reveal 260ms var(--ease)",
        settle: "settle 280ms var(--ease) backwards",
        fade: "fade 240ms var(--ease) backwards",
        stamp: "stamp 320ms var(--ease) backwards",
        "from-left": "from-left 700ms var(--ease) backwards",
        "from-right": "from-right 700ms var(--ease) backwards",
      },
      fontFamily: {
        mono: ["ui-monospace", "SF Mono", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
    },
  },
  plugins: [
    // The sidebar only collapses where it is a column; see bootScript in app/sidebar.ts.
    plugin(({ addVariant }) => addVariant("collapsed", '@media (min-width: 768px) { :root[data-sidebar="collapsed"] & }')),
  ],
};

export default config;
