import type { ReactNode } from "react";
import type { Citation, Project } from "../api";
import type { Turn } from "./Chat";

/** One answer: streamed text with [n] citation chips, the source list, and the "not found" state. */
export default function Answer({ turn, project }: { turn: Turn; project: Project | null }) {
  const byN = new Map(turn.citations.map((c) => [c.n, c]));
  const waiting = turn.status === "streaming" && !turn.answer;

  return (
    <div className="answer">
      <div className="answer-body">
        {waiting ? (
          <div className="thinking">
            Searching {project ? project.name : "all projects"}
            <span className="dots" />
          </div>
        ) : (
          renderMarkdown(turn.answer, byN)
        )}
        {turn.status === "streaming" && turn.answer && <span className="cursor" />}
      </div>

      {turn.status === "stopped" && <div className="note">Stopped.</div>}
      {turn.status === "error" && <div className="error">{turn.error}</div>}

      {turn.citations.length > 0 && (
        <div className="sources">
          <div className="sources-title">Sources</div>
          <ol>
            {turn.citations.map((c) => (
              <li key={c.n} id={`src-${turn.id}-${c.n}`}>
                <a href={c.url} target="_blank" rel="noreferrer">
                  <span className="src-n">{c.n}</span>
                  <span className="src-main">
                    <span className="src-title">{c.title}</span>
                    {c.section && c.section !== c.title && <span className="src-section"> › {c.section}</span>}
                    <span className="src-meta">
                      {c.space_key} · updated {formatDate(c.last_modified)}
                    </span>
                  </span>
                </a>
              </li>
            ))}
          </ol>
        </div>
      )}

      {turn.found === false && turn.status !== "error" && (
        <div className="not-found">
          <div>
            <strong>Not in the documentation.</strong> ConRAG didn't find a sourced answer
            {project ? ` in ${project.name}` : ""}, so it won't guess.
          </div>
          {/* Phase 1 next step: send the question to the owning team's Question Queue (FR-QQ). */}
          <button className="ghost" disabled title="The Question Queue is the next step of the build">
            Ask the {project ? `${project.name} team` : "owning team"} (coming soon)
          </button>
        </div>
      )}
    </div>
  );
}

// ---- a small, safe Markdown subset: paragraphs, lists, headings, **bold**, `code`, [n] citations ----

function renderMarkdown(text: string, cites: Map<number, Citation>): ReactNode[] {
  const out: ReactNode[] = [];
  const lines = text.split("\n");
  let list: { ordered: boolean; items: string[] } | null = null;
  let para: string[] = [];

  const flushPara = () => {
    if (para.length) out.push(<p key={out.length}>{inline(para.join(" "), cites)}</p>);
    para = [];
  };
  const flushList = () => {
    if (!list) return;
    const items = list.items.map((item, i) => <li key={i}>{inline(item, cites)}</li>);
    out.push(list.ordered ? <ol key={out.length}>{items}</ol> : <ul key={out.length}>{items}</ul>);
    list = null;
  };

  for (const raw of lines) {
    const line = raw.trimEnd();
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
    const numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    const heading = /^#{1,6}\s+(.*)$/.exec(line);
    if (bullet || numbered) {
      flushPara();
      const ordered = Boolean(numbered);
      if (!list || list.ordered !== ordered) {
        flushList();
        list = { ordered, items: [] };
      }
      list.items.push((bullet ?? numbered)![1]);
    } else if (heading) {
      flushPara();
      flushList();
      out.push(<h4 key={out.length}>{inline(heading[1], cites)}</h4>);
    } else if (!line.trim()) {
      flushPara();
      flushList();
    } else if (list && /^\s{2,}/.test(raw)) {
      list.items[list.items.length - 1] += " " + line.trim();
    } else {
      flushList();
      para.push(line.trim());
    }
  }
  flushPara();
  flushList();
  return out;
}

const INLINE_RE = /(\*\*[^*]+\*\*|`[^`]+`|\[\d+\])/g;

function inline(text: string, cites: Map<number, Citation>): ReactNode[] {
  return text.split(INLINE_RE).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) return <code key={i}>{part.slice(1, -1)}</code>;
    const cite = /^\[(\d+)\]$/.exec(part);
    if (cite) {
      const n = Number(cite[1]);
      const c = cites.get(n);
      return c ? (
        <a key={i} className="cite" href={c.url} target="_blank" rel="noreferrer" title={`${c.title}${c.section ? " › " + c.section : ""}`}>
          {n}
        </a>
      ) : (
        <span key={i} className="cite pending">
          {n}
        </span>
      );
    }
    return part;
  });
}

function formatDate(iso: string) {
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}
