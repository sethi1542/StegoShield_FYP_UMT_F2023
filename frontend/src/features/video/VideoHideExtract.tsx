"use client";

import { useEffect, useState, type FormEvent } from "react";
import styles from "./VideoHideExtract.module.css";

type Mode = "hide" | "extract";
type Download = { url: string; filename: string; label: string };

const MAX_VIDEO_BYTES = 1024 * 1024 * 1024;
const MAX_PAYLOAD_BYTES = 64 * 1024 * 1024;

function formatSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function responseFilename(response: Response, fallback: string): string {
  const disposition = response.headers.get("content-disposition") ?? "";
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  if (encoded) return decodeURIComponent(encoded.replace(/^"|"$/g, ""));
  return disposition.match(/filename="?([^";]+)"?/i)?.[1] ?? fallback;
}

export default function VideoHideExtract() {
  const [mode, setMode] = useState<Mode>("hide");
  const [coverVideo, setCoverVideo] = useState<File | null>(null);
  const [payloadFile, setPayloadFile] = useState<File | null>(null);
  const [hiddenVideo, setHiddenVideo] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [download, setDownload] = useState<Download | null>(null);
  const [apiState, setApiState] = useState<"checking" | "ready" | "offline">("checking");

  useEffect(() => {
    let mounted = true;
    fetch("/api/engine-health")
      .then((response) => {
        if (!response.ok) throw new Error("API unavailable");
        if (mounted) setApiState("ready");
      })
      .catch(() => {
        if (mounted) setApiState("offline");
      });
    return () => { mounted = false; };
  }, []);

  useEffect(() => () => {
    if (download) URL.revokeObjectURL(download.url);
  }, [download]);

  function changeMode(nextMode: Mode) {
    setMode(nextMode);
    setError("");
    setDownload(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setDownload(null);

    if (mode === "hide" && (!coverVideo || !payloadFile)) {
      setError("Choose both a cover video and the file you want to hide.");
      return;
    }
    if (mode === "extract" && !hiddenVideo) {
      setError("Choose the StegoShield video you want to recover from.");
      return;
    }
    if (mode === "hide" && coverVideo && coverVideo.size > MAX_VIDEO_BYTES) {
      setError("The cover video exceeds the 1 GB upload limit.");
      return;
    }
    if (mode === "extract" && hiddenVideo && hiddenVideo.size > MAX_VIDEO_BYTES) {
      setError("The video exceeds the 1 GB upload limit.");
      return;
    }
    if (mode === "hide" && payloadFile && payloadFile.size > MAX_PAYLOAD_BYTES) {
      setError("The payload exceeds the current 64 MB limit.");
      return;
    }

    const form = new FormData();
    if (mode === "hide") {
      form.append("cover_video", coverVideo as File);
      form.append("payload_file", payloadFile as File);
    } else {
      form.append("hidden_video", hiddenVideo as File);
    }

    setBusy(true);
    try {
      const response = await fetch(`/api/video/${mode}`, { method: "POST", body: form });
      if (!response.ok) {
        const body = await response.json().catch(() => null) as { detail?: string } | null;
        throw new Error(body?.detail ?? `Request failed (${response.status}).`);
      }
      const blob = await response.blob();
      const filename = responseFilename(response, mode === "hide" ? "stegoshield-hidden.mkv" : "recovered-payload.bin");
      setDownload({
        url: URL.createObjectURL(blob),
        filename,
        label: mode === "hide" ? "Hidden video is ready" : "Recovered file is ready",
      });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The operation failed. Check that the local API is running.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={styles.workspace} aria-labelledby="tool-title">
      <div className={styles.windowBar}>
        <span className={styles.windowIcon} aria-hidden="true" />
        <span>Video workspace</span>
        <span className={`${styles.apiBadge} ${styles[`api${apiState}`]}`} role="status">
          <span className={styles.dot} aria-hidden="true" />
          {apiState === "ready" ? "Local engine ready" : apiState === "offline" ? "Local engine offline" : "Checking local engine"}
        </span>
      </div>
      <div className={styles.topline}>
        <h2 id="tool-title">Hide or recover a file</h2>
      </div>

      <div className={styles.tabs} role="tablist" aria-label="Video action">
        <button type="button" role="tab" aria-selected={mode === "hide"} className={mode === "hide" ? styles.activeTab : ""} onClick={() => changeMode("hide")}>
          Hide a file
        </button>
        <button type="button" role="tab" aria-selected={mode === "extract"} className={mode === "extract" ? styles.activeTab : ""} onClick={() => changeMode("extract")}>
          Recover a file
        </button>
      </div>

      <form className={styles.form} onSubmit={submit}>
        {mode === "hide" ? (
          <>
            <FilePicker
              id="cover-video"
              title="Cover video"
              description="The video that will carry your file. Output is saved as a lossless MKV."
              file={coverVideo}
              accept="video/*"
              onChange={setCoverVideo}
            />
            <FilePicker
              id="payload-file"
              title="File to hide"
              description="Text, PDF, ZIP, or another file. Maximum size: 64 MB."
              file={payloadFile}
              onChange={setPayloadFile}
            />
          </>
        ) : (
          <FilePicker
            id="hidden-video"
            title="StegoShield video"
            description="Select the original hidden-video MKV. Re-encoded or resized videos may not recover."
            file={hiddenVideo}
            accept="video/*,.mkv"
            onChange={setHiddenVideo}
          />
        )}

        {error && <p className={styles.error} role="alert">{error}</p>}
        {download && (
          <div className={styles.result} role="status">
            <div>
              <strong>{download.label}</strong>
              <span>{download.filename}</span>
            </div>
            <a href={download.url} download={download.filename}>Download file <span aria-hidden="true">↓</span></a>
          </div>
        )}

        <div className={styles.formFooter}>
          <p>{mode === "hide" ? "One video + one payload · up to 1 GB video and 64 MB payload" : "One video · up to 1 GB"}</p>
          <button className={styles.submit} type="submit" disabled={busy || apiState !== "ready"}>
            {busy ? "Working…" : mode === "hide" ? "Hide file in video" : "Recover hidden file"}
            {!busy && <span aria-hidden="true">→</span>}
          </button>
        </div>
      </form>

      <div className={styles.note}>
        <span className={styles.noteIcon} aria-hidden="true">i</span>
        <p><strong>Keep the hidden video intact.</strong> Re-encoding, resizing, or changing its frame rate can damage the embedded file. This feature hides and recovers data; it does not scan for hidden content.</p>
      </div>
    </section>
  );
}

function FilePicker({
  id,
  title,
  description,
  file,
  accept,
  onChange,
}: {
  id: string;
  title: string;
  description: string;
  file: File | null;
  accept?: string;
  onChange: (file: File | null) => void;
}) {
  return (
    <div className={styles.fileField}>
      <div className={styles.fieldCopy}>
        <label htmlFor={id}>{title}</label>
        <p>{description}</p>
      </div>
      <label className={`${styles.dropzone} ${file ? styles.hasFile : ""}`} htmlFor={id}>
        <input id={id} type="file" accept={accept} onChange={(event) => onChange(event.target.files?.[0] ?? null)} />
        <span className={styles.fileIcon} aria-hidden="true">{file ? "✓" : "+"}</span>
        {file ? (
          <span className={styles.fileDetails}><strong>{file.name}</strong><small>{formatSize(file.size)} · Click to change</small></span>
        ) : (
          <span className={styles.fileDetails}><strong>Choose a file</strong><small>Browse this computer</small></span>
        )}
        <span className={styles.browse}>Browse</span>
      </label>
    </div>
  );
}
