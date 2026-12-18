import { publicConfig } from "@/lib/api/public-config";
import Status from "./status";

export const metadata = { title: "내 민원 · 달빛신호등" };

export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ code: string }>;
  searchParams: Promise<{ t?: string }>;
}) {
  return (
    <Status
      code={(await params).code}
      token={(await searchParams).t ?? ""}
      initial={await publicConfig()}
    />
  );
}
