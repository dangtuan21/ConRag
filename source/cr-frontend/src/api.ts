// Calls to cr-backend. The session is an httpOnly cookie, so every request sends credentials.

export type User = { email: string; name: string; account_id: string; groups: string[] };

export type Project = {
  project_id: string;
  name: string;
  team_id: string;
  space_key: string;
  aliases: string[];
};

export type Citation = {
  n: number;
  title: string;
  url: string;
  page_id: string;
  project_id: string;
  space_key: string;
  section: string;
  last_modified: string;
  score: number;
};

export type AskEvent =
  | { type: "token"; text: string }
  | { type: "citations"; found: boolean; citations: Citation[] }
  | { type: "done" }
  | { type: "error"; message: string };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const resp = await fetch(path, {
    credentials: "same-origin",
    ...init,
    headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
  });
  if (!resp.ok) {
    let message = `Request failed (${resp.status})`;
    try {
      const body = await resp.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(resp.status, message);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  me: () => request<User>("/api/auth/me"),
  config: () => request<{ password_required: boolean }>("/api/config"),
  login: (email: string, password: string) =>
    request<User>("/api/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),
  logout: () => request<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
  projects: () => request<Project[]>("/api/projects"),
};

/** Streams an answer as server-sent events. POST, so EventSource can't be used: read the body by hand. */
export async function ask(
  question: string,
  projectId: string | null,
  onEvent: (event: AskEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const resp = await fetch("/api/ask", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({ question, project_id: projectId }),
    signal,
  });
  if (!resp.ok || !resp.body) {
    throw new ApiError(resp.status, resp.status === 401 ? "Your session has ended. Sign in again." : `Request failed (${resp.status})`);
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const data = block
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trim())
        .join("\n");
      if (data) onEvent(JSON.parse(data) as AskEvent);
    }
  }
}
