import { headers } from "next/headers";
import Dashboard from "./dashboard";
export default async function Page() {
  return <Dashboard nonce={(await headers()).get("x-nonce") ?? ""} />;
}
