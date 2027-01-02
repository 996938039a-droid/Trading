import { useEffect, useState, type ReactNode } from "react";
import { doc, type Live } from "./data.ts";
import { GLOSSARY } from "./glossary.ts";

export function useLoad<T>(load: () => Promise<T>, key: string): { data?: T; error?: string; reload: () => void } {
  const [state, set] = useState<{ data?: T; error?: string; key?: string }>({});
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    let live = true;
    load().then((data) => live && set({ data, key }), (e: Error) => live && set({ error: e.message, key }));
    return () => { live = false; };
  }, [key, turn]);
  return state.key === key ? { ...state, reload: () => setTurn(turn + 1) } : { reload: () => setTurn(turn + 1) };
}

export function Page<T>({ name, children }: { name: string; children: (data: T) => ReactNode }) {
  const { data, error } = useLoad<T>(() => doc<T>(name), name);
  if (error) return <p className="notice">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  return <>{children(data)}</>;
}

export function Card({ title, children, wide, full, write, idea }: { title?: ReactNode; children: ReactNode; wide?: boolean; full?: boolean; write?: boolean; idea?: boolean }) {
  return <section className={`card${full ? " full" : wide ? " wide" : ""}${write ? " write" : ""}${idea ? " idea" : ""}`}>{title && <h2>{title}</h2>}{children}</section>;
}

export function Term({ word, children }: { word: string; children?: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <span className="term">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}>{children ?? word}</button>
      {open && <span className="tip" onClick={() => setOpen(false)}>{GLOSSARY[word]}</span>}
    </span>
  );
}

export function Updated({ at }: { at: string }) {
  const old = Date.now() - new Date(at).getTime() > 3.5 * 24 * 3600 * 1000;
  return <p className={old ? "updated old" : "updated"}>{old ? "Old data: " : ""}updated {new Date(at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</p>;
}

/** The live document, re-read every ten seconds. `fresh` is false when the computer has stopped sending. */
export function useLive(): { live?: Live; fresh: boolean } {
  const [state, set] = useState<{ live?: Live; fresh: boolean }>({ fresh: false });
  useEffect(() => {
    let on = true;
    // after the close, the smaller stocks' prices are in a second, larger list, read much less often
    let rest: Pick<Live, "date" | "prices"> | undefined, asked = 0;
    const read = async () => {
      const live = await doc<Live>("live");
      if (live.closing && Date.now() - asked > 300_000) {
        asked = Date.now();
        rest = await doc<Pick<Live, "date" | "prices">>("closes").catch(() => undefined);
      }
      const prices = live.closing && rest?.date === live.date ? { ...rest.prices, ...live.prices } : live.prices;
      if (on) set({ live: { ...live, prices }, fresh: Date.now() - new Date(live.as_of).getTime() < 90_000 });
    };
    const again = () => read().catch(() => {});
    again();
    const timer = setInterval(again, 10_000);
    return () => { on = false; clearInterval(timer); };
  }, []);
  return state;
}
