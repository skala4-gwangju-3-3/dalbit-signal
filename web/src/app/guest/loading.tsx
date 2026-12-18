import { Brand } from "@/components/ui/brand";

export default function Loading() {
  return (
    <>
      <Brand />
      <main className="wrap">
        <p className="skeleton" role="status">열고 있어요…</p>
      </main>
    </>
  );
}
