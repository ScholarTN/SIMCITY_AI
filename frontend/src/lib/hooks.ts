import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get } from "./api";

export interface AsyncState<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
}

/** Fetch JSON from the API; re-fetches when `path` changes. `path = null` disables the request. */
export function useApi<T>(path: string | null): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState<boolean>(path !== null);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  const latest = useRef(0);

  useEffect(() => {
    if (path === null) {
      setLoading(false);
      return;
    }
    const id = ++latest.current;
    setLoading(true);
    setError(null);
    get<T>(path)
      .then((d) => id === latest.current && setData(d))
      .catch((e: ApiError) => {
        if (id !== latest.current) return;
        setError(e);
        setData(null);
      })
      .finally(() => id === latest.current && setLoading(false));
  }, [path, tick]);

  return { data, error, loading, reload };
}
