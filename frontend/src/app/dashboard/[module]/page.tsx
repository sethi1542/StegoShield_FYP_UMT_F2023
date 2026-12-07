import { notFound } from "next/navigation";
import VideoHideExtract from "@/features/video/VideoHideExtract";
import { modules } from "../modules";

export default async function ModulePage({ params }: { params: Promise<{ module: string }> }) {
  const { module: slug } = await params;
  const workspace = modules.find((item) => item.slug === slug);
  if (!workspace) notFound();

  return (
    <>
      <header className="dashboardHeading">
        <h1>{workspace.name}</h1>
        <p>{workspace.summary}</p>
      </header>
      {workspace.available ? <VideoHideExtract /> : <p className="modulePlaceholder">This module is planned for a future milestone.</p>}
    </>
  );
}
