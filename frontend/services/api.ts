const API = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

export type Diet = "veg" | "nonveg" | "jain" | "eggetarian";
export type Dish = { id: string; name: string; veg_type: string; jain_friendly: boolean; spice_level: number; allergens: string[]; price: number; prep_minutes: number; eta_minutes: number | null };
export type Restaurant = { id: string; name: string; city: string; cuisine: string; rating: number; matching_dishes: Dish[] };
export type Cart = {
  id: string; version: number;
  items: { dish_id: string; dish_name: string; quantity: number; line_total: number }[];
  subtotal: number; service_fee: number; delivery_fee: number; tax: number; total: number;
  hard_budget: number | null; remaining_budget: number | null; estimated_delivery_minutes: number | null;
  validation_status: string; warnings: string[];
};
export type Preview = { cart: Cart; delivery_address: { address: string; city: string }; confirmation_id: string; expires_at: string; additional_confirmation_required: boolean };
export type Order = { id: string; status: string; total: number; estimated_delivery_at: string; created_at: string; history: { status: string; changed_at: string }[] };
export type Profile = { id: string; email: string; name: string; city: string; diet: Diet; allergens: string[]; budget: number | null; prefer_spicy: boolean | null; address: { address: string; city: string } | null };
export type Constraints = { quantity?: number; hard_budget?: number; request_allergens?: string[]; dietary_preference?: Diet; max_eta_minutes?: number };
export type ToolActivity = { name: string; status: "started" | "completed" | "rejected"; duration_ms?: number; summary: string };
export type ChatTurn = { message: string; conversation_id?: string; request_id: string };
export type ChatResult = {
  conversation_id: string; message: string; tool_trace: ToolActivity[];
  recommendations: Restaurant[]; order_id?: string; show_orders?: boolean; preview?: Preview; cart?: Cart; constraints?: Constraints;
};

export class ApiError extends Error {
  constructor(message: string, public status: number, public code?: string) { super(message); }
}

async function request(path: string, init: RequestInit = {}) {
  const token = localStorage.getItem("twiggy_token");
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${API}${path}`, { ...init, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = Array.isArray(body.detail)
      ? body.detail.map((issue: { loc: string[]; msg: string }) => `${issue.loc.at(-1)}: ${issue.msg}`).join(", ")
      : body.detail;
    throw new ApiError(body.error?.message ?? detail ?? "Request failed", response.status, body.error?.code);
  }
  return response;
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  return (await request(path, init)).json();
}

export function send<T>(path: string, method: string, body?: object) {
  return api<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
}

export function createDemoSession() {
  return send<{ token: string }>("/api/eval/token", "POST", { diet: "veg", allergens: [], city: "Bengaluru", budget: 600 });
}

export async function streamChat(
  turn: ChatTurn,
  onTool: (tool: ToolActivity) => void,
  onText: (text: string) => void,
): Promise<ChatResult> {
  const response = await request("/api/genie/chat/stream", {
    method: "POST", body: JSON.stringify(turn), headers: { Accept: "text/event-stream" },
  });
  const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader();
  const interrupted = "The chat connection ended before Genie confirmed the result. Retry this turn to recover it.";
  if (!reader) throw new Error(interrupted);
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) throw new Error(interrupted);
      buffer += value;
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const data = frame.split("\n").find(line => line.startsWith("data: "));
        if (data) {
          const event = JSON.parse(data.slice(6));
          if (frame.startsWith("event: error")) throw new Error(event.message);
          if (event.type === "tool") onTool(event);
          if (event.type === "text") onText(event.text);
          if (event.type === "final") return event.result;
        }
        boundary = buffer.indexOf("\n\n");
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

export async function streamOrder(id: string, signal: AbortSignal, onStatus: (order: Order) => void) {
  const response = await request(`/api/orders/${id}/events`, { signal, headers: { Accept: "text/event-stream" } });
  const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader();
  if (!reader) return;
  let buffer = "";
  try {
    while (!signal.aborted) {
      const { value, done } = await reader.read();
      if (done) return;
      buffer += value;
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const event = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        if (event.startsWith("event: close")) return;
        const data = event.split("\n").find(line => line.startsWith("data: "));
        if (data) onStatus(JSON.parse(data.slice(6)));
        boundary = buffer.indexOf("\n\n");
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

export const money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format;
export const localTime = (value: string) => new Date(/Z$|[+-]\d\d:\d\d$/.test(value) ? value : value + "Z").toLocaleString();
