if (window.location.pathname.replace(/\/$/, '') === '/widget') {
  import('./widget/main.jsx');
} else {
  import('./main.jsx');
}
