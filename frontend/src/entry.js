if (window.location.pathname.replace(/\/$/, '') === '/widget') {
  import('./widget/main.jsx');
} else {
  const fonts = document.createElement('link');
  fonts.rel = 'stylesheet';
  fonts.href = 'https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap';
  document.head.append(fonts);
  import('./main.jsx');
}
