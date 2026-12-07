import Link from "next/link";
import { modules } from "./modules";

export default function Dashboard() {
  return (
    <>
      <header className="dashboardHeading">
        <h1>Dashboard</h1>
        <p>Choose a workspace to get started.</p>
      </header>
      <ul className="moduleGrid">
        {modules.map((module) => (
          <li key={module.slug}>
            <Link href={`/dashboard/${module.slug}`}>
              <span className={module.available ? "moduleStatus available" : "moduleStatus"}>{module.available ? "Available" : "Planned"}</span>
              <h2>{module.name}</h2>
              <p>{module.summary}</p>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
