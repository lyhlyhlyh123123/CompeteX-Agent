/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "Segoe UI", "Microsoft YaHei", "Arial", "sans-serif"],
      },
      colors: {
        ink: "#182026",
      },
    },
  },
  plugins: [],
}
