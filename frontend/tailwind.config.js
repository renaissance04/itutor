/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#eef0ff',
          100: '#e0e4ff',
          200: '#c7cdff',
          300: '#a3acff',
          400: '#7f8bf5',
          500: '#5267E8',
          600: '#4456cf',
          700: '#3846a8',
          800: '#2e3a86',
          900: '#28336e',
        },
        surface: '#F8FAFC',
        ink: {
          DEFAULT: '#172033',
          muted: '#64748B',
          soft: '#94A3B8',
        },
        success: '#22A06B',
        warning: '#D99A2B',
        danger: '#DC5A5A',
      },
      borderRadius: {
        card: '12px',
        btn: '8px',
      },
      boxShadow: {
        card: '0 1px 2px rgba(16,24,40,0.04), 0 1px 3px rgba(16,24,40,0.06)',
        pop: '0 8px 24px rgba(16,24,40,0.12)',
      },
      fontFamily: {
        sans: ['Inter', '"Noto Sans SC"', 'system-ui', 'sans-serif'],
      },
      keyframes: {
        'fade-up': {
          from: { opacity: 0, transform: 'translateY(6px)' },
          to: { opacity: 1, transform: 'translateY(0)' },
        },
        'fade-in': {
          from: { opacity: 0 },
          to: { opacity: 1 },
        },
      },
      animation: {
        'fade-up': 'fade-up 200ms ease-out',
        'fade-in': 'fade-in 180ms ease-out',
      },
    },
  },
  plugins: [],
}
