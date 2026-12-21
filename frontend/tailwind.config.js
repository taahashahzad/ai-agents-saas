/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        indigo: {
          50: '#e7f5f1', 100: '#d0eee6', 200: '#abded3', 300: '#72c5b7',
          400: '#329d91', 500: '#087e75', 600: '#006b63', 700: '#005951',
          800: '#094942', 900: '#103b37', 950: '#082b29',
        },
        slate: {
          50: '#f7f9f9', 100: '#eef3f3', 200: '#dbe4e4', 300: '#b5c4c5',
          400: '#627477', 500: '#526669', 600: '#43585b', 700: '#31474a',
          800: '#21373b', 900: '#17252b', 950: '#0e1d21',
        },
      },
      fontFamily: {
        sans: ['Segoe UI', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
