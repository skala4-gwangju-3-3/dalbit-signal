import Report from "./report";
export default async function Page({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  return <Report token={(await params).token} />;
}
