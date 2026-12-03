import { useEffect, useState } from 'react';
import api from '../../api';
import { getErrorMessage, isCanceled } from '../../utils/errors';

export const adminApi = '/api/v1/admin';
export const encode = encodeURIComponent;

export function useDebouncedSearch(value) {
  const [search, setSearch] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(value), 250);
    return () => window.clearTimeout(timer);
  }, [value]);
  return search;
}

export function useReport(path, params = {}) {
  const encoded = JSON.stringify(params);
  const key = path + encoded;
  const [reload, setReload] = useState(0);
  const [state, setState] = useState({ key: '', data: null, error: '' });

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    api.get(adminApi + path, { params: JSON.parse(encoded), signal: controller.signal })
      .then(({ data }) => {
        if (!controller.signal.aborted) setState({ key, data, error: '' });
      })
      .catch((error) => {
        if (!controller.signal.aborted && !isCanceled(error)) {
          setState({ key, data: null, error: getErrorMessage(error) });
        }
      });
    return () => controller.abort();
  }, [path, encoded, key, reload]);

  function retry() {
    setState({ key: '', data: null, error: '' });
    setReload((previous) => previous + 1);
  }

  return { data: state.key === key ? state.data : null, error: state.key === key ? state.error : '', retry };
}
