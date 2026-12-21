const paths = {
  reset: <path d="M4 11a8 8 0 1 1 2 6M4 5v6h6" />,
  send: <path d="M12 20V4m-7 7 7-7 7 7" />,
  sparkle: <><path d="M12 2.5 14.6 9.4 21.5 12l-6.9 2.6-2.6 6.9-2.6-6.9L2.5 12l6.9-2.6L12 2.5Z"/><path d="M20 2v4m-2-2h4"/></>,
  chat: <path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H4l1.8-3.7A7.5 7.5 0 1 1 20 11.5Z"/>,
  globe: <><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18Z"/></>,
  book: <><path d="M12 6v14M3 4h4a5 5 0 0 1 5 3 5 5 0 0 1 5-3h4v14h-4a6 6 0 0 0-5 2 6 6 0 0 0-5-2H3V4Z"/></>,
  bolt: <path d="m13 2-9 12h7l-1 8 10-12h-7l1-8Z"/>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18m-12 5 2 2 4-4"/></>,
  check: <path d="m5 12 4 4L19 6"/>,
  chevron: <path d="m6 9 6 6 6-6"/>,
  play: <path d="m8 5 12 7-12 7V5Z"/>,
  file: <><path d="M13 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10Z"/><path d="M13 3v7h7M8 14h8m-8 3h5"/></>,
  sliders: <><path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="2" fill="white"/><circle cx="15" cy="17" r="2" fill="white"/></>,
  layers: <><path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5"/></>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  code: <path d="m7 7-5 5 5 5m10-10 5 5-5 5m-3-13-4 16"/>,
  food: <path d="M4 3v5a3 3 0 0 0 6 0V3M7 3v18m13 0V3a5 5 0 0 0-5 5v5h5"/>,
  clinic: <path d="M9 3h6v6h6v6h-6v6H9v-6H3V9h6z"/>,
  bag: <><path d="M4 8h16l1 13H3L4 8Zm4 1V6a4 4 0 0 1 8 0v3"/></>,
  briefcase: <><rect x="3" y="7" width="18" height="14" rx="2"/><path d="M8 7V4h8v3M3 13h18m-11 0v2h4v-2"/></>,
  menu: <path d="M4 6h16M4 12h16M4 18h16"/>,
  close: <path d="m6 6 12 12M18 6 6 18"/>,
  more: <><circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/></>,
  plus: <path d="M12 5v14M5 12h14"/>,
  minus: <path d="M5 12h14"/>,
};

export function Icon({ name, size = 20 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {paths[name]}
    </svg>
  );
}

export function BrandMark() {
  return (
    <svg width="28" height="28" viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <path d="M13.1 4.1a3.3 3.3 0 0 1 5.8 0l11 20.3a2.7 2.7 0 0 1-2.4 4h-2.7L16 12.2 7.2 28.4H4.5a2.7 2.7 0 0 1-2.4-4l11-20.3Z" fill="currentColor"/>
      <path d="m11.7 24.4 3-5.4a1.5 1.5 0 0 1 2.6 0l3 5.4a1.5 1.5 0 0 1-1.3 2.3h-6a1.5 1.5 0 0 1-1.3-2.3Z" fill="currentColor" opacity=".7"/>
    </svg>
  );
}
