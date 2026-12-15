import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { api, ApiError, ask, type Citation, type Project, type User } from "../api";
import Answer from "./Answer";

export type Turn = {
  id: number;
  question: string;
  projectId: string | null;
  answer: string;
  status: "streaming" | "done" | "stopped" | "error";
  found?: boolean;
  citations: Citation[];
  error?: string;
};

const SUGGESTIONS: Record<string, string[]> = {
  phoenix: ["Does Phoenix support refunds?", "What is the Phoenix API rate limit?", "Who is on call for Phoenix?"],
  atlas: ["What are the goals of Project Atlas?", "How does Atlas depend on Phoenix?", "What are Atlas's service levels?"],
};
const DEFAULT_SUGGESTIONS = ["Which currencies does Phoenix support?", "What is the timeline for Project Atlas?"];

let nextId = 1;

type Props = { user: User; onSignOut: () => void; onSessionExpired: () => void };

export default function Chat({ user, onSignOut, onSessionExpired }: Props) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectsError, setProjectsError] = useState("");
  const [projectId, setProjectId] = useState<string | null>(() => localStorage.getItem("conrag.project"));
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const streaming = turns.some((t) => t.status === "streaming");

  useEffect(() => {
    api
      .projects()
      .then((list) => {
        setProjects(list);
        setProjectId((id) => (id && list.some((p) => p.project_id === id) ? id : null));
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) onSessionExpired();
        else setProjectsError(err.message);
      });
  }, [onSessionExpired]);

  useEffect(() => {
    if (projectId) localStorage.setItem("conrag.project", projectId);
    else localStorage.removeItem("conrag.project");
  }, [projectId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  const update = (id: number, patch: (t: Turn) => Partial<Turn>) =>
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...patch(t) } : t)));

  async function send(question: string) {
    question = question.trim();
    if (!question || streaming) return;
    const id = nextId++;
    setTurns((all) => [...all, { id, question, projectId, answer: "", status: "streaming", citations: [] }]);
    setDraft("");
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await ask(
        question,
        projectId,
        (event) => {
          if (event.type === "token") update(id, (t) => ({ answer: t.answer + event.text }));
          else if (event.type === "citations") update(id, () => ({ found: event.found, citations: event.citations }));
          else if (event.type === "error") update(id, () => ({ status: "error", error: event.message }));
        },
        controller.signal,
      );
      update(id, (t) => ({ status: t.status === "streaming" ? "done" : t.status }));
    } catch (err) {
      if (controller.signal.aborted) {
        update(id, () => ({ status: "stopped" }));
      } else if (err instanceof ApiError && err.status === 401) {
        onSessionExpired();
      } else {
        update(id, () => ({ status: "error", error: err instanceof Error ? err.message : "Something went wrong." }));
      }
    } finally {
      abortRef.current = null;
      inputRef.current?.focus();
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    send(draft);
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(draft);
    }
  }

  const project = projects.find((p) => p.project_id === projectId) ?? null;
  const suggestions = (projectId && SUGGESTIONS[projectId]) || DEFAULT_SUGGESTIONS;

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo">C</span> ConRAG
        </div>
        <label className="project-select">
          <span>Project</span>
          <select
            value={projectId ?? ""}
            onChange={(e) => setProjectId(e.target.value || null)}
            disabled={streaming}
          >
            <option value="">All projects</option>
            {projects.map((p) => (
              <option key={p.project_id} value={p.project_id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <div className="spacer" />
        <button className="ghost" onClick={() => setTurns([])} disabled={streaming || turns.length === 0}>
          New chat
        </button>
        <div className="user" title={`${user.email}\nGroups: ${user.groups.join(", ") || "none"}`}>
          <span className="avatar">{initials(user.name)}</span>
          <span className="user-name">{user.name}</span>
        </div>
        <button className="ghost" onClick={onSignOut}>
          Sign out
        </button>
      </header>

      <main className="conversation">
        {projectsError && <div className="banner error">{projectsError}</div>}
        {turns.length === 0 ? (
          <div className="empty">
            <h1>Ask about {project ? project.name : "any project"}</h1>
            <p className="muted">
              Answers come only from the project's Confluence pages, with a link to every source. If the docs don't
              cover it, ConRAG says so instead of guessing.
            </p>
            <div className="suggestions">
              {suggestions.map((s) => (
                <button key={s} className="suggestion" onClick={() => send(s)}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          turns.map((t) => (
            <section key={t.id} className="turn">
              <div className="question">
                <div className="bubble">{t.question}</div>
              </div>
              <Answer turn={t} project={projects.find((p) => p.project_id === t.projectId) ?? null} />
            </section>
          ))
        )}
        <div ref={endRef} />
      </main>

      <form className="composer" onSubmit={onSubmit}>
        <textarea
          ref={inputRef}
          value={draft}
          rows={1}
          autoFocus
          placeholder={project ? `Ask about ${project.name}…` : "Ask about any project…"}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          maxLength={2000}
        />
        {streaming ? (
          <button type="button" className="stop" onClick={() => abortRef.current?.abort()}>
            Stop
          </button>
        ) : (
          <button className="primary" disabled={!draft.trim()}>
            Ask
          </button>
        )}
      </form>
    </div>
  );
}

function initials(name: string) {
  return name
    .split(/\s+/)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
}
