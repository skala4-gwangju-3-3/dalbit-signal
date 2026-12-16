import { useCallback, useEffect, useState } from "react";
// Resident pages read once. Only a pending receipt needs the polling runtime.
export function useResource<T>(
  fetcher: (() => Promise<T>) | undefined,
  poll?: (item: T) => number,
) {
  const [version, bump] = useState(0);
  const refetch = useCallback(() => bump((n) => n + 1), []);
  const [state, update] = useState<{ data?: T; error?: Error }>({});
  useEffect(() => {
    if (!fetcher) return;
    let active = true;
    let stop: (() => void) | undefined;
    const read = async () => {
      const data = await fetcher();
      if (!active) return;
      update({ data });
      if (!poll || !poll(data)) return;
      const { watch } = await import("./watch");
      if (active) stop = watch(fetcher, data, poll, update);
    };
    void read().catch((error) => {
      if (active) update((s) => ({ ...s, error }));
    });
    return () => {
      active = false;
      stop?.();
    };
  }, [fetcher, poll, version]);
  return { ...state, refetch };
}
