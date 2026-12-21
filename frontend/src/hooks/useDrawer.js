import { useEffect, useState } from 'react';
import useFocusBoundary from './useFocusBoundary';

export default function useDrawer(query, open, onClose) {
  const [mobile, setMobile] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const update = () => setMobile(media.matches);
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, [query]);
  return useFocusBoundary(open && mobile, onClose);
}
