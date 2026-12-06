/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bg: "#0B1120",
        sidebar: "#101827",
        card: "#151F30",
        elevated: "#1B2840",
        line: "#24324A",
        primary: { DEFAULT: "#2563EB", hover: "#1D4ED8" },
        accent: "#06B6D4",
        fg: "#F8FAFC",
        muted: "#94A3B8",
        success: "#10B981",
        warning: "#F59E0B",
        danger: "#EF4444",
      },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      borderRadius: { lg: "10px", md: "8px", sm: "6px" },
    },
  },
  plugins: [],
};
