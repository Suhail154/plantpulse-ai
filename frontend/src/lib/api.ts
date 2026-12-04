const API_URL = (import.meta.env.VITE_API_URL || "http://localhost:8000/api/v1").replace(/\/$/, "");
let token = localStorage.getItem("plantpulse_token");
export function setToken(value: string | null) { token = value; if (value) localStorage.setItem("plantpulse_token", value); else localStorage.removeItem("plantpulse_token"); }
export function getToken() { return token; }
export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(`${API_URL}${path}`, { ...options, headers });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const detail = payload.detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
export type User = { user_id: string; factory_id: string; email: string; full_name: string; role: string };
export type Equipment = { id: string; equipment_code: string; name: string; equipment_type: string; manufacturer?: string; model_number?: string; location?: string; status: string };
export type WorkOrder = { id: string; equipment_id: string; title: string; priority: string; status: string; due_at?: string; created_at: string; assigned_to_user_id?: string | null; response_sla_status?: string; resolution_sla_status?: string; sla_response_due_at?: string; sla_resolution_due_at?: string; maintenance_checklist?: string[]; maintenance_checklist_completed_items?: string[]; maintenance_checklist_notes?: string | null; description?: string | null; started_at?: string | null; completed_at?: string | null; first_response_at?: string | null };
export type Notification = { id: string; title: string; message: string; is_read: boolean; created_at: string; event_type: string };
