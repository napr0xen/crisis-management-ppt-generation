import { useEffect, useRef, useState, type MouseEvent } from "react";
import {
  ApiError,
  chat,
  getConflicts,
  getRun,
  listArtifacts,
  listProjects,
  listTemplates,
  uploadFile,
  type ChatBody,
  type DoneEvent,
  type LibraryTemplate,
  type ResolveResult,
} from "../api";
import { CONNECTION_LOST, stageOf, type Message, type Session, type Stage } from "../store";
import ConflictCard from "./ConflictCard";
import Markdown from "./Markdown";

const ACCEPT = ".pdf,.docx,.xlsx,.pptx,.csv,.txt";
const STEPS: [Stage, string][] = [
  ["ingesting", "Ingesting"],
  ["analyzing", "Analyzing template"],
  ["mapping", "Mapping"],
  ["rendering", "Rendering"],
];
const MAX_MESSAGES = 50; // api: pipe/chat takes 1..50 messages
const RECOVER_MS = 5000;
const RECOVER_FOR_MS = 60 * 60_000;

// the deck already exists: one failed read must not hide it
async function retry<T>(read: () => Promise<T>, tries = 4): Promise<T> {
  for (let i = 1; ; i++) {
    try {
      return await read();
    } catch (e) {
      if (i === tries) throw e;
      await new Promise((ok) => setTimeout(ok, 1000));
    }
  }
}

async function finishedRun(projectId: string, runId: string): Promise<Partial<Message>> {
  const [run, conflicts] = await Promise.all([
    retry(() => getRun(projectId, runId)),
    retry(() => getConflicts(projectId, runId)),
  ]);
  const { id, summary, artifact } = run;
  return { stage: "done", projectId, runId: id, summary, artifact, conflicts };
}

type Props = {
  session: Session;
  update: (fn: (s: Session) => Session) => void;
};

function Progress({ stage, status }: { stage?: Stage; status?: string }) {
  const at = stage === "done" ? STEPS.length : STEPS.findIndex(([s]) => s === stage);
  return (
    <div className="mt-2">
      <ol className="flex flex-wrap gap-2 text-xs">
        {STEPS.map(([s, label], i) => (
          <li
            key={s}
            className={`rounded-full px-2 py-0.5 ${
              i < at
                ? "bg-emerald-100 text-emerald-800"
                : i === at
                  ? "animate-pulse bg-indigo-100 text-indigo-800"
                  : "bg-slate-100 text-slate-400"
            }`}
          >
            {label}
          </li>
        ))}
      </ol>
      {/* always rendered: a live region added together with its text is not announced */}
      <div aria-live="polite" className="mt-1 text-xs text-slate-500">
        {status}
      </div>
    </div>
  );
}

// a run's reply text carries its own signed link, which expires: the card replaces it
const REPLY_LINK = /\n*\[[^\]]*\]\([^)\s]*\/v1\/artifacts\/[^)\s]*\)(\nThe download link expires[^\n]*)?/g;

function DownloadCard({ message }: { message: Message }) {
  const { artifact, version, projectId, runId } = message;
  if (!artifact) return null;
  // a signed link lasts minutes and the chat is kept for good: sign a new one on each click
  async function download(e: MouseEvent) {
    if (!projectId || !runId) return;
    e.preventDefault();
    const run = await getRun(projectId, runId).catch(() => null);
    window.location.assign((run?.artifact ?? artifact!).download_url);
  }
  return (
    <a
      href={artifact.download_url}
      onClick={download}
      className="mt-3 flex items-center gap-3 rounded-lg border border-emerald-300 bg-emerald-50 p-3 hover:bg-emerald-100"
    >
      <span className="rounded bg-emerald-600 px-2 py-1 text-xs font-bold uppercase text-white">
        {artifact.format}
      </span>
      <span className="flex-1">
        <span className="block text-sm font-medium text-slate-900">{artifact.filename}</span>
        <span className="block text-xs text-slate-500">
          {(artifact.size_bytes / 1024).toFixed(0)} KB{version ? ` · version ${version}` : ""}
        </span>
      </span>
      <span className="text-sm font-medium text-emerald-700">Download</span>
    </a>
  );
}

export default function ChatView({ session, update }: Props) {
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [template, setTemplate] = useState("");
  const [library, setLibrary] = useState<LibraryTemplate[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const busy = session.messages.some((m) => m.pending);
  const last = session.messages.at(-1);
  // shortcut: a conflict re-render is also "newer than the lost reply", so a chat that can
  // re-render is not searched; match on a run id if the API ever sends it before the stream ends
  const rerenders = session.messages.some((m) => m.conflicts?.length || m.version);
  const lost =
    !rerenders && last?.error === CONNECTION_LOST && !last.artifact && last.startedAt ? last : null;

  useEffect(() => {
    listTemplates()
      .then((r) => setLibrary(r.items))
      .catch(() => setLibrary([]));
  }, []);
  useEffect(() => {
    // a block body: Chrome returns a Promise here, which React would call as the cleanup
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [session.messages.length, last?.content, last?.artifact, last?.error]);

  const patch = (id: string, p: Partial<Message> | ((m: Message) => Partial<Message>)) =>
    update((s) => ({
      ...s,
      messages: s.messages.map((m) =>
        m.id === id ? { ...m, ...(typeof p === "function" ? p(m) : p) } : m,
      ),
    }));

  // a lost reply's job goes on in the server: look for its deck until another message is sent
  useEffect(() => {
    if (!lost) return;
    const { id, startedAt = 0 } = lost;
    let stopped = false;
    let timer: number | undefined;
    async function look() {
      if (stopped || Date.now() > startedAt + RECOVER_FOR_MS) return;
      try {
        const project = (await listProjects()).find((p) => p.openwebui_chat_id === session.id);
        // shortcut: browser and server clocks are assumed to be one machine's
        const made = project
          ? (await listArtifacts(project.id)).find((a) => Date.parse(a.created_at) >= startedAt)
          : undefined;
        if (made) {
          const final = await finishedRun(project!.id, made.mapping_run_id);
          if (!stopped) patch(id, { ...final, error: undefined });
          return;
        }
      } catch {
        // the server may be restarting: look again
      }
      if (!stopped) timer = window.setTimeout(look, RECOVER_MS);
    }
    look();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [lost?.id]);

  async function send() {
    const chatId = session.id;
    const attached = files;
    const pptx = attached.filter((f) => f.name.toLowerCase().endsWith(".pptx"));
    const content =
      text.trim() ||
      (template || pptx.length
        ? "Fill the template using the attached sources."
        : "Summarize the attached documents.");
    const user: Message = {
      id: crypto.randomUUID(),
      role: "user",
      content,
      files: attached.map((f) => f.name),
    };
    const reply: Message = {
      id: crypto.randomUUID(),
      role: "assistant",
      content: "",
      pending: true,
      startedAt: Date.now(),
    };
    const history = [...session.messages, user]
      .filter((m) => m.content)
      .slice(-MAX_MESSAGES)
      .map(({ role, content }) => ({ role, content }));
    update((s) => ({
      ...s,
      title: s.messages.length ? s.title : content.slice(0, 60),
      messages: [...s.messages, user, reply],
    }));
    setText("");
    setFiles([]);
    const chosen = template;
    setTemplate("");

    try {
      const body: ChatBody = { messages: history, files: [] };
      const notes: string[] = [];
      for (const [i, f] of attached.entries()) {
        patch(reply.id, { status: `Uploading ${f.name} (${i + 1}/${attached.length})` });
        const fileId = crypto.randomUUID();
        try {
          const up = await uploadFile(chatId, f, fileId);
          body.files.push({ openwebui_file_id: fileId, filename: f.name });
          if (chosen === `att:${f.name}`) body.template_document_id = up.document_id;
        } catch (e) {
          const note = `Could not upload ${f.name}: ${(e as Error).message}`;
          // without the chosen template the router could silently fill a different one
          if (chosen === `att:${f.name}`) {
            // into empty boxes only: something newer may have been typed during the upload
            setText((now) => now || text);
            setFiles((now) => (now.length ? now : attached));
            setTemplate((now) => now || chosen);
            throw new Error([...notes, note].join("\n"));
          }
          notes.push(note);
        }
      }
      if (chosen.startsWith("lib:")) body.library_template_id = chosen.slice(4);
      if (notes.length) patch(reply.id, { content: notes.join("\n") + "\n\n" });

      let done: DoneEvent | undefined;
      await chat(chatId, body, {
        status: (d) => patch(reply.id, (m) => ({ status: d, stage: stageOf(d) ?? m.stage })),
        delta: (c) => patch(reply.id, (m) => ({ content: m.content + c + "\n\n" })),
        error: (_code, message) => patch(reply.id, { error: message }),
        done: (d) => (done = d),
      });
      if (!done) throw new Error(CONNECTION_LOST);
      const final: Partial<Message> = { pending: false, status: undefined };
      if (done.mapping_run_id && done.artifact_id) {
        const run = finishedRun(done.project_id, done.mapping_run_id).catch((e) => {
          // the deck exists: anything but a refusal leaves it to be looked up again
          throw e instanceof ApiError && e.status < 500 ? e : new Error(CONNECTION_LOST);
        });
        Object.assign(final, await run);
      }
      patch(reply.id, final);
    } catch (e) {
      patch(reply.id, { pending: false, status: undefined, error: (e as Error).message });
    }
  }

  async function resolved(msg: Message, r: ResolveResult) {
    patch(msg.id, {
      runId: r.mapping_run_id,
      version: r.version,
      conflicts: r.remaining_conflicts,
      artifact: r.artifact,
    });
    if (r.artifact) return;
    // the render did not finish within the API's wait: poll the run until its artifact exists
    for (let i = 0; i < 120; i++) {
      await new Promise((ok) => setTimeout(ok, 1000));
      const run = await getRun(msg.projectId!, r.mapping_run_id).catch(() => null);
      if (run?.status === "failed") {
        patch(msg.id, { error: "Re-rendering failed." });
        return;
      }
      if (run?.artifact) {
        patch(msg.id, { artifact: run.artifact });
        return;
      }
    }
    patch(msg.id, { error: "Re-rendering is taking longer than expected, so no file is ready yet." });
  }

  const pptxAttached = files.filter((f) => f.name.toLowerCase().endsWith(".pptx"));

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 space-y-4 overflow-y-auto p-6">
        {session.messages.length === 0 && (
          <div className="mx-auto mt-24 max-w-md text-center text-slate-500">
            Attach source documents (PDF, DOCX, XLSX) and pick a template to generate a filled
            deck, or ask a question about your documents.
          </div>
        )}
        {session.messages.map((m) => (
          <div key={m.id} className={m.role === "user" ? "flex justify-end" : ""}>
            <div
              className={`max-w-3xl rounded-xl px-4 py-3 text-sm ${
                m.role === "user" ? "bg-indigo-600 text-white" : "bg-white shadow-sm"
              }`}
            >
              {m.content && (
                <Markdown text={(m.runId ? m.content.replace(REPLY_LINK, "") : m.content).trim()} />
              )}
              {!!m.files?.length && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {m.files.map((f) => (
                    <span key={f} className="rounded bg-indigo-500 px-2 py-0.5 text-xs">
                      {f}
                    </span>
                  ))}
                </div>
              )}
              {m.pending && <Progress stage={m.stage} status={m.status} />}
              {m.error && <div className="mt-2 text-red-700">{m.error}</div>}
              <DownloadCard message={m} />
              {!!m.conflicts?.length && m.projectId && m.runId && (
                <ConflictCard
                  key={m.runId}
                  projectId={m.projectId}
                  runId={m.runId}
                  conflicts={m.conflicts}
                  onResolved={(r) => resolved(m, r)}
                />
              )}
            </div>
          </div>
        ))}
        <div ref={bottom} />
      </div>

      <form
        className="border-t bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!busy && (text.trim() || files.length || template)) send();
        }}
      >
        {!!files.length && (
          <div className="mb-2 flex flex-wrap gap-2">
            {files.map((f) => (
              <span
                key={f.name}
                className="flex items-center gap-1 rounded-full bg-slate-100 px-3 py-1 text-xs"
              >
                {f.name}
                <button
                  type="button"
                  aria-label={`Remove ${f.name}`}
                  className="text-slate-400 hover:text-slate-700"
                  onClick={() => {
                    setFiles(files.filter((x) => x !== f));
                    if (template === `att:${f.name}`) setTemplate("");
                  }}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
        <div className="flex flex-wrap items-end gap-2 sm:flex-nowrap">
          <input
            ref={fileInput}
            type="file"
            multiple
            accept={ACCEPT}
            hidden
            onChange={(e) => {
              const picked = Array.from(e.target.files ?? []);
              setFiles([...files, ...picked.filter((p) => !files.some((f) => f.name === p.name))]);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            onClick={() => fileInput.current?.click()}
            className="rounded-md border px-3 py-2 text-sm hover:bg-slate-50"
          >
            Attach
          </button>
          <select
            aria-label="Template"
            value={template}
            onChange={(e) => setTemplate(e.target.value)}
            className="max-w-56 rounded-md border px-2 py-2 text-sm"
          >
            <option value="">Template: auto</option>
            {library.length > 0 && (
              <optgroup label="Library">
                {library.map((t) => (
                  <option key={t.id} value={`lib:${t.id}`}>
                    {t.name}
                  </option>
                ))}
              </optgroup>
            )}
            {pptxAttached.length > 0 && (
              <optgroup label="Attached">
                {pptxAttached.map((f) => (
                  <option key={f.name} value={`att:${f.name}`}>
                    {f.name}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
          <textarea
            rows={1}
            value={text}
            placeholder="Ask a question or describe the deck to generate"
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              // Enter also confirms an IME composition, which is not a submit
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
            className="order-first w-full resize-none rounded-md border px-3 py-2 text-sm sm:order-none sm:w-auto sm:flex-1"
          />
          <button
            disabled={busy}
            className="ml-auto rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            Send
          </button>
        </div>
      </form>
    </div>
  );
}
