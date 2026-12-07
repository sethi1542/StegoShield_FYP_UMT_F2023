import Link from "next/link";
import AuthForm from "./AuthForm";

export default async function Home({ searchParams }: { searchParams: Promise<{ auth?: string }> }) {
  const { auth } = await searchParams;
  return (
    <main className="appShell">
      <header className="appHeader">
        <Link className="brand" href="/"><span className="brandMark" aria-hidden="true">S</span>StegoShield</Link>
        <span className="localPill"><span /> DIGITAL FORENSICS</span>
      </header>
      <div className="heroLayout accountLayout">
        <section className="hero" aria-labelledby="page-title">
          <p className="heroKicker">STEGANALYSIS WORKSPACE</p>
          <h1 id="page-title">Your digital forensics workspace.</h1>
          <p className="heroIntro">Sign in to access StegoShield’s tools from your dashboard.</p>
        </section>
        <AuthForm authResult={auth} />
      </div>
    </main>
  );
}
