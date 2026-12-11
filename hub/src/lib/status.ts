/** The truth about the model servers (GET /api/status): the hub never calls a stopped server "real". */
export type RoleStatus = { role: string; configured: boolean; ok: boolean; model: string; detail: string; start: string };
export type Status = { embed: RoleStatus; setup: RoleStatus; vibe: RoleStatus };

/** What a failed request says to a person: the API's own sentence (FastAPI's `detail`), else the status and text. */
export function apiMessage(status: number, body: string): string {
  try {
    const detail = (JSON.parse(body) as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
  } catch { /* not JSON */ }
  const text = body.trim().slice(0, 300);
  return text ? `${status}: ${text}` : `The server answered ${status}.`;
}

/** An error as a sentence: no «Error:» prefix. */
export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

/** Why a role's button is off, or null when it can run. A role the profile does not have is a stub badge instead. */
export function serverNote(s: RoleStatus | undefined, what: string): string | null {
  if (!s || s.ok || !s.configured) return null;
  return `${what}${s.model ? ` (${s.model})` : ""} is not running: ${s.detail}.`;
}

/** The footer word for a capability: offline is a state of its own, not "real". */
export function capLook(v: string): "stub" | "offline" | "" {
  return v === "stub" || v === "fake" ? "stub" : v === "offline" ? "offline" : "";
}
