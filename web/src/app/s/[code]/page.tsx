import Status from "./status";
export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ code: string }>;
  searchParams: Promise<{ t?: string }>;
}) {
  return (
    <Status code={(await params).code} token={(await searchParams).t ?? ""} />
  );
}
