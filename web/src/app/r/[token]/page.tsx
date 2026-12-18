import { publicConfig } from "@/lib/api/public-config";
import Report from "./report";

export const metadata = { title: "민원 접수 · 달빛신호등" };

export default async function Page({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  return <Report token={(await params).token} initial={await publicConfig()} />;
}
