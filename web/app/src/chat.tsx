// Chat with the model on the owner's computer: directly when the app is opened there, otherwise through the database.
import { useRef, useState, type FormEvent } from "react";
import { askLater, cloud, replyTo } from "./data.ts";

type Meta = { symbol?: string; included: string[]; cut: string[]; left_out: string[]; missing: string[] };
type Turn = { question: string; answer: string; thinking: string; meta?: Meta; unmatched?: string[]; error?: string; done: boolean; started: number; seconds?: number; waiting?: boolean };

export function Chat({ symbol }: { symbol?: string }) {
  return (
    <>
      <h1>Ask about your data.</h1>
      <div className="grid"><Talk symbol={symbol} /></div>
    </>
  );
}

/** The conversation itself. With `fixed`, every question is about that one stock. */
export function Talk({ symbol, fixed }: { symbol?: string; fixed?: boolean }) {
  const [about, setAbout] = useState(symbol ?? "");
  const [question, setQuestion] = useState("");
  const [turns, set] = useState<Turn[]>([]);
  const stop = useRef<AbortController>(null);
  const busy = turns.length > 0 && !turns[turns.length - 1].done;

  async function send(event: FormEvent) {
    event.preventDefault();
    const asked = question.trim();
    if (!asked || busy) return;
    const history = turns.filter((t) => t.answer).slice(-2).flatMap((t) => [{ role: "user", content: t.question }, { role: "assistant", content: t.answer }]);
    const turn: Turn = { question: asked, answer: "", thinking: "", done: false, started: Date.now() };
    set((all) => [...all, turn]);
    setQuestion("");
    const show = () => set((all) => [...all.slice(0, -1), { ...turn }]);
    stop.current = new AbortController();
    try {
      if (cloud) {
        const id = await askLater(about, asked, history);
        turn.waiting = true;
        show();
        while (!stop.current.signal.aborted) {
          await new Promise((next) => setTimeout(next, 5000));
          const got = await replyTo(id);
          Object.assign(turn, { answer: got.answer, thinking: got.thinking, meta: got.meta ?? undefined, unmatched: got.unmatched ?? undefined, error: got.error ?? undefined, waiting: got.status === "waiting" });
          show();
          if (got.status === "done" || got.status === "failed") break;
        }
        if (stop.current.signal.aborted) turn.error = "Stopped watching. Your computer may still answer it.";
      } else {
      const reply = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, signal: stop.current.signal,
        body: JSON.stringify({ question: asked, symbol: about, history }) });
      if (!reply.ok || !reply.body) throw new Error(`Error ${reply.status}`);
      const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
      let rest = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const rows = (rest + value).split("\n");
        rest = rows.pop()!;
        for (const row of rows.filter(Boolean)) {
          const got = JSON.parse(row);
          if (got.meta) turn.meta = got.meta;
          if (got.text) turn.answer += got.text;
          if (got.thinking) turn.thinking += got.thinking;
          if (got.error) turn.error = got.error;
          if (got.done) turn.unmatched = got.done.unmatched;
        }
        show();
      }
      }
    } catch (error) {
      turn.error = stop.current.signal.aborted ? "Stopped." : String(error);
    }
    turn.done = true;
    turn.seconds = Math.round((Date.now() - turn.started) / 1000);
    show();
  }

  return (
    <>
        {turns.map((t, i) => (
          <section className="card full chat" key={i}>
            <p><b>{t.question}</b></p>
            {t.thinking && <details><summary>{t.answer || t.done ? "Its working" : "Thinking…"}</summary><p className="muted said">{t.thinking}</p></details>}
            <p className="said">{t.answer || (!t.done && !t.thinking ? (t.waiting ? "Waiting for your laptop to pick this up. It must be on and awake." : "Reading your data. The first words can take a few minutes.") : "")}</p>
            {t.error && <p className="down">{t.error}</p>}
            {!!t.unmatched?.length && <p className="down">Not found in your data, so do not rely on: {t.unmatched.join(", ")}. It may have worked them out or made them up.</p>}
            {t.meta && <details><summary>What it was given{t.meta.symbol ? ` about ${t.meta.symbol}` : ""}{t.meta.cut.length + t.meta.left_out.length ? " (not everything fitted)" : ""}</summary>
              <p className="muted">Sent: {t.meta.included.join(", ") || "nothing"}.</p>
              {!!t.meta.cut.length && <p>Cut short to fit: {t.meta.cut.join(", ")}.</p>}
              {!!t.meta.left_out.length && <p>Did not fit: {t.meta.left_out.join(", ")}.</p>}
              {!!t.meta.missing.length && <p className="muted">Nothing stored for: {t.meta.missing.join(", ")}.</p>}
            </details>}
            {t.done && <p className="muted">Took {Math.floor(t.seconds! / 60)} min {t.seconds! % 60} s.</p>}
          </section>
        ))}
        <section className="card full write">
          <form onSubmit={send}>
            {!fixed && <label>Stock, if the question is about one<input value={about} onChange={(e) => setAbout(e.target.value.toUpperCase())} placeholder="For example SONACOMS" /></label>}
            <label>Your question<textarea rows={3} value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="What does the data say about this stock?" /></label>
            <div className="actions"><button type="submit" disabled={busy || !question.trim()}>Ask</button>{busy && <button type="button" className="ghost" onClick={() => stop.current?.abort()}>Stop</button>}</div>
          </form>
          <p className="muted">A finance-trained model on your laptop{cloud ? ", which must be on and awake" : ""}. It is slow, it cannot predict prices, and it can be wrong.</p>
        </section>
    </>
  );
}
