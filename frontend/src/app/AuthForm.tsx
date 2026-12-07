"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";

const googleErrors: Record<string, string> = {
  "google-unavailable": "Google sign-in has not been configured on this server.",
  "google-failed": "Google sign-in could not be completed. Please try again.",
  "google-email-in-use": "This email already has a StegoShield account. Sign in with your password.",
};

export default function AuthForm({ authResult }: { authResult?: string }) {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [googleEnabled, setGoogleEnabled] = useState(false);
  const [error, setError] = useState(authResult && Object.hasOwn(googleErrors, authResult) ? googleErrors[authResult] : "");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch("/api/auth/google/status")
      .then((response) => response.ok ? response.json() : null)
      .then((body) => setGoogleEnabled(body?.enabled === true))
      .catch(() => setGoogleEnabled(false));
    fetch("/api/auth/session", { cache: "no-store" })
      .then((response) => { if (response.ok) router.replace("/dashboard"); })
      .catch(() => {});
  }, [router]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const form = new FormData(event.currentTarget);
    try {
      const response = await fetch(`/api/auth/${mode}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: form.get("email"), password: form.get("password") }),
      });
      if (response.ok) {
        router.replace("/dashboard");
        return;
      }
      const body = await response.json().catch(() => null);
      setError(typeof body?.detail === "string" ? body.detail : "Check your email and password and try again.");
    } catch {
      setError("The authentication service is unavailable. Try again in a moment.");
    }
    setBusy(false);
  }

  const signUp = mode === "signup";
  return (
    <section className="accountPanel" aria-labelledby="account-heading">
      <div className="accountBar">StegoShield account</div>
      <div className="accountBody">
        <div className="accountModes" aria-label="Account action">
          <button type="button" disabled={busy} aria-pressed={!signUp} onClick={() => { setMode("login"); setError(""); }}>Log in</button>
          <button type="button" disabled={busy} aria-pressed={signUp} onClick={() => { setMode("signup"); setError(""); }}>Sign up</button>
        </div>
        <h2 id="account-heading">{signUp ? "Create your account" : "Log in to StegoShield"}</h2>
        <form className="accountForm" onSubmit={submit}>
          <label>Email<input name="email" type="email" autoComplete="email" maxLength={254} required /></label>
          <label>Password<input key={mode} name="password" type="password" autoComplete={signUp ? "new-password" : "current-password"} minLength={signUp ? 12 : undefined} maxLength={128} required /></label>
          {signUp && <p className="accountHint">Use at least 12 characters.</p>}
          {error && <p className="accountError" role="alert">{error}</p>}
          <button className="accountPrimary" disabled={busy}>{busy ? "Please wait…" : signUp ? "Create account" : "Log in"}</button>
        </form>
        <div className="accountGoogle">
          {googleEnabled ? (
            <a className="accountSecondary" href="/api/auth/google">Continue with Google</a>
          ) : (
            <><button type="button" className="accountSecondary" disabled>Continue with Google</button><p className="accountHint">Google sign-in requires server configuration.</p></>
          )}
        </div>
      </div>
    </section>
  );
}
