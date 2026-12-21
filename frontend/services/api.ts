const API = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

export type Cart = { id: string; items: Array<{dish_id:string;dish_name:string;quantity:number;line_total:number}>; subtotal:number; service_fee:number; delivery_fee:number; tax:number; total:number; validation_status:string; warnings:string[] };
export type ChatResult = { conversation_id:string; message:string; tool_trace:Array<{name:string;duration_ms:number;summary:string}>; recommendations:Array<{id:string;name:string;matching_dishes:Array<{id:string;name:string;price:number;rating:number;eta_minutes:number}>}> };

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = typeof window !== "undefined" ? localStorage.getItem("twiggy_token") : null;
  const response = await fetch(`${API}${path}`, { ...init, headers: { "Content-Type": "application/json", ...(token ? {Authorization:`Bearer ${token}`} : {}), ...init.headers } });
  if (!response.ok) throw new Error((await response.json()).error?.message ?? "Request failed");
  return response.json();
}

export async function createDemoSession() {
  const result = await api<{token:string}>("/api/eval/token", {method:"POST",body:JSON.stringify({diet:"veg",allergens:[],city:"Bengaluru",budget:600})});
  localStorage.setItem("twiggy_token", result.token);
  return result.token;
}

