"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { modules } from "./modules";

export default function Navigation({ email }: { email: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);

  async function logout() {
    setBusy(true);
    setError(false);
    try {
      const response = await fetch("/api/auth/logout", { method: "POST" });
      if (!response.ok) throw new Error();
      router.replace("/");
      router.refresh();
    } catch {
      setError(true);
      setBusy(false);
    }
  }

  return (
    <aside className="dashboardSidebar">
      <Link className="brand" href="/dashboard"><span className="brandMark" aria-hidden="true">S</span>StegoShield</Link>
      <nav aria-label="Workspace">
        <Link href="/dashboard" aria-current={pathname === "/dashboard" ? "page" : undefined}>Dashboard</Link>
        {modules.map((module) => {
          const path = `/dashboard/${module.slug}`;
          return <Link key={path} href={path} aria-current={pathname === path ? "page" : undefined}>{module.name}</Link>;
        })}
      </nav>
      <div className="dashboardAccount">
        <span title={email}>{email}</span>
        <button type="button" className="accountSecondary" onClick={logout} disabled={busy}>{busy ? "Signing out…" : "Sign out"}</button>
        {error && <p className="accountError" role="alert">Could not sign out. Try again.</p>}
      </div>
    </aside>
  );
}
