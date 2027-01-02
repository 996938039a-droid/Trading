// Two places the data can come from: the server on this computer, or the owner's Supabase project.
import { createClient, type SupabaseClient } from "@supabase/supabase-js";

export type Note = { symbol: string; decision: "take" | "skip" | "note"; note: string; created_at?: string };

const url = import.meta.env.VITE_SUPABASE_URL as string | undefined;
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined;
export const onThisComputer = ["127.0.0.1", "localhost"].includes(location.hostname);

export const cloud: SupabaseClient | null = !onThisComputer && url && key ? createClient(url, key) : null;

async function local<T>(path: string, body?: unknown): Promise<T> {
  const reply = await fetch(path, body === undefined ? undefined
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!reply.ok) throw new Error(reply.status === 404 ? "No data yet. Run: uv run tr publish" : `Error ${reply.status}`);
  return reply.json();
}

export async function doc<T>(name: string): Promise<T> {
  if (!cloud) return local<T>(`/api/doc/${encodeURIComponent(name)}`);
  const { data, error } = await cloud.from("documents").select("data").eq("name", name).maybeSingle();
  if (error) throw new Error(error.message);
  if (!data) throw new Error("No data yet. It appears after the next morning run.");
  return data.data as T;
}

export async function journal(): Promise<Note[]> {
  if (!cloud) return local<Note[]>("/api/journal");
  const { data, error } = await cloud.from("journal").select("*").order("created_at", { ascending: false }).limit(200);
  if (error) throw new Error(error.message);
  return data as Note[];
}

export async function addNote(note: Note): Promise<void> {
  if (!cloud) { await local("/api/journal", note); return; }
  const { error } = await cloud.from("journal").insert(note);
  if (error) throw new Error(error.message);
}

export async function isPaused(): Promise<boolean> {
  if (!cloud) return (await local<{ paused: boolean }>("/api/paused")).paused;
  const { data, error } = await cloud.from("settings").select("kill_switch").single();
  if (error) throw new Error(error.message);
  return data.kill_switch;
}

/** False for someone invited to look. The database refuses their changes whatever this says. */
export async function isOwner(): Promise<boolean> {
  if (!cloud) return true;
  const { data, error } = await cloud.rpc("is_owner");
  return error ? true : data === true;
}

export async function setPaused(paused: boolean): Promise<void> {
  if (!cloud) { await local("/api/paused", { paused }); return; }
  const { data, error } = await cloud.from("settings")
    .update({ kill_switch: paused, updated_at: new Date().toISOString() }).eq("id", true).select();
  if (error) throw new Error(error.message);
  if (!data?.length) throw new Error("Not saved: this account is not the owner.");
}

export type FakeOrder = { symbol: string; side: "buy" | "sell" | "cancel" | "update" | "chart"; qty?: number; stop?: number; target?: number; entry?: number; trigger_when?: "above" | "below"; valid_days?: number; term?: "intraday" | "swing" | "long"; created_at?: string };

/** Asks the computer to fill a fake order at the next market open. It never reaches a broker. */
export async function fakeOrder(order: FakeOrder): Promise<void> {
  if (!cloud) { await local("/api/orders", order); return; }
  const { error } = await cloud.from("fake_orders").insert(order);
  if (error) throw new Error(error.message);
}

export async function fakeOrders(): Promise<FakeOrder[]> {
  if (!cloud) return local<FakeOrder[]>("/api/orders");
  const { data, error } = await cloud.from("fake_orders").select("*").order("created_at", { ascending: false }).limit(50);
  if (error) throw new Error(error.message);
  return data as FakeOrder[];
}

export async function uploadedReports(): Promise<string[]> {
  if (!cloud) return local<string[]>("/api/reports");
  const { data, error } = await cloud.storage.from("reports").list("", { limit: 1000 });
  if (error) throw new Error(error.message);
  return data.map((f) => f.name);
}

export async function uploadReport(name: string, file: File): Promise<void> {
  if (file.size > 50 * 1024 * 1024) throw new Error("The file is larger than 50 MB.");
  if ((await file.slice(0, 4).text()) !== "%PDF") throw new Error("That file is not a PDF.");
  if (!cloud) {
    const reply = await fetch(`/api/report?name=${encodeURIComponent(name)}`, { method: "POST", headers: { "Content-Type": "application/pdf" }, body: file });
    if (!reply.ok) throw new Error(`Upload failed (${reply.status})`);
    return;
  }
  const { error } = await cloud.storage.from("reports").upload(name, file, { upsert: true, contentType: "application/pdf" });
  if (error) throw new Error(error.message);
}

export type Plan = { symbol: string; stop: number; target: number; qty: number; created_at?: string };

/** The newest saved plan for each stock. */
export async function plans(): Promise<Record<string, Plan>> {
  let rows: Plan[];
  if (!cloud) rows = await local<Plan[]>("/api/plans");
  else {
    const { data, error } = await cloud.from("my_plans").select("*").order("created_at", { ascending: false }).limit(500);
    if (error) throw new Error(error.message);
    rows = data as Plan[];
  }
  const out: Record<string, Plan> = {};
  for (const r of rows) out[r.symbol] ??= r;
  return out;
}

export async function savePlan(plan: Plan): Promise<void> {
  if (!cloud) { await local("/api/plans", plan); return; }
  const { error } = await cloud.from("my_plans").insert(plan);
  if (error) throw new Error(error.message);
}

export async function turnOnNotifications(publicKey: string): Promise<void> {
  if (!cloud) throw new Error("Notifications work in the online app on your phone.");
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) throw new Error("This browser cannot receive notifications. Use Chrome on your phone.");
  if ((await Notification.requestPermission()) !== "granted") throw new Error("Notifications are blocked for this site. Allow them in the browser's site settings.");
  const worker = await navigator.serviceWorker.ready;
  const raw = atob(publicKey.replace(/-/g, "+").replace(/_/g, "/"));
  const key = Uint8Array.from(raw, (c) => c.charCodeAt(0));
  const old = await worker.pushManager.getSubscription();
  if (old) await old.unsubscribe();
  const made = (await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key })).toJSON();
  const { error } = await cloud.from("push_subscriptions").insert({ endpoint: made.endpoint, p256dh: made.keys!.p256dh, auth: made.keys!.auth });
  if (error) throw new Error(error.message);
}

export type Live = {
  as_of: string; date: string; closing?: "provisional"; prices: Record<string, { last: number; open: number; high: number; low: number; prev?: number }>;
  mine: { cash: number; value: number; charges?: number; holdings: { symbol: string; qty: number; entry: number; last: number; stop: number; day?: string; pnl: number }[]; requests: { symbol: string; side: string; qty: number | null; status: string; note: string; created_at: string; entry?: number | null }[] };
};

export type Reply = { status: "waiting" | "answering" | "done" | "failed"; answer: string; thinking: string; meta?: any; unmatched?: string[]; error?: string };

/** Online, a question is left for the computer at home, which answers it with its own model. */
export async function askLater(symbol: string, question: string, history: unknown[]): Promise<string> {
  const { data, error } = await cloud!.from("chat_questions").insert({ symbol: symbol || null, question, history }).select("id").single();
  if (error) throw new Error(error.message);
  return data.id;
}

export type Asked = Reply & { id: string; question: string; created_at: string; updated_at: string };

/** The latest questions about one stock (or, with no symbol, about no stock), oldest first. */
export async function askedBefore(symbol: string): Promise<Asked[]> {
  const all = cloud!.from("chat_questions").select("id,question,status,answer,thinking,meta,unmatched,error,created_at,updated_at");
  const { data, error } = await (symbol ? all.eq("symbol", symbol) : all.is("symbol", null)).order("created_at", { ascending: false }).limit(5);
  if (error) throw new Error(error.message);
  return (data as Asked[]).reverse();
}

export async function replyTo(id: string): Promise<Reply> {
  const { data, error } = await cloud!.from("chat_questions").select("status,answer,thinking,meta,unmatched,error").eq("id", id).single();
  if (error) throw new Error(error.message);
  return data as Reply;
}
