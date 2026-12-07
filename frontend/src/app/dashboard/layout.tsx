import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import Navigation from "./Navigation";

export default async function DashboardLayout({ children }: { children: ReactNode }) {
  const session = (await cookies()).get("stegoshield_session");
  if (!session) redirect("/");
  const backend = process.env.STEGO_BACKEND_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
  const response = await fetch(`${backend}/api/auth/session`, {
    headers: { Cookie: `stegoshield_session=${session.value}` },
    cache: "no-store",
  }).catch(() => null);
  if (!response || !response.ok) redirect("/");

  const { email } = await response.json() as { email: string };

  return (
    <div className="dashboardShell">
      <Navigation email={email} />
      <main className="dashboardMain">{children}</main>
    </div>
  );
}
