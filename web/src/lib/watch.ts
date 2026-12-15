import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { interval } from "./time";
import { Problem } from "./api/client";
export function watch<T>(
  queryFn: () => Promise<T>,
  initialData: T,
  poll: (item: T) => number,
  update: (s: { data?: T; error?: Error }) => void,
) {
  const client = new QueryClient();
  client.mount();
  const observer = new QueryObserver<T>(client, {
    queryKey: ["receipt"],
    queryFn,
    initialData: () => initialData,
    retry: false,
    refetchOnMount: false,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: (q) => !!q.state.data && !!poll(q.state.data),
    refetchInterval: (q) =>
      q.state.error instanceof Problem && q.state.error.status === 404
        ? false
        : interval(poll(q.state.data ?? initialData)),
  });
  const unsubscribe = observer.subscribe(({ data, error }) =>
    update({ data, error: error ?? undefined }),
  );
  return () => {
    unsubscribe();
    client.unmount();
    client.clear();
  };
}
