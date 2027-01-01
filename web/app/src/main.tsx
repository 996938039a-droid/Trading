import { StrictMode, useEffect, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { cloud, isOwner, onThisComputer } from "./data.ts";
import { Chat } from "./chat.tsx";
import { Buy, Desks, Health, IndustryList, Journal, Macro, Performance, Portfolio, Scenario, Settings, Stock, Strategies, Today, Pairs } from "./screens.tsx";
import "./style.css";

const ICONS: Record<string, string> = {
  chat: "M4 5h16v11H9l-5 4z",
  pairs: "M7 7a3 3 0 100 .1M17 17a3 3 0 100 .1M9.5 9.5l5 5M15 5h4v4M9 19H5v-4",
  industry: "M3 21h18M5 21V9l5 3V9l5 3V5h4v16",
  today: "M3 11l9-8 9 8M5 10v10h14V10", strategies: "M4 20V10m6 10V4m6 16v-7m4 7H2", desks: "M12 3a6 6 0 00-3 11v3h6v-3a6 6 0 00-3-11zM9 21h6",
  portfolio: "M4 7h16v13H4zM9 7V4h6v3M4 12h16", buy: "M12 5v14M5 12h14", journal: "M6 3h12v18H6zM9 8h6M9 12h6",
  macro: "M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18M12 3a9 9 0 100 18 9 9 0 000-18z", scenario: "M9 3h6M10 3v6l-5 10h14L14 9V3",
  performance: "M3 17l6-6 4 4 8-9M15 6h6v6", health: "M6 3h9l4 4v14H6zM9 13h6M12 10v6", settings: "M4 7h10m4 0h2M4 17h4m4 0h8M14 4v6M8 14v6", more: "M5 12h.01M12 12h.01M19 12h.01",
};
const Icon = ({ name }: { name: string }) => <svg viewBox="0 0 24 24" aria-hidden="true"><path d={ICONS[name]} /></svg>;

const MENU = [["today", "Today"], ["strategies", "Strategies"], ["desks", "Ideas"], ["portfolio", "Portfolio"], ["buy", "Buy a stock"], ["journal", "Journal"], ...(onThisComputer ? [["chat", "Chat"]] : []), ["pairs", "Pairs"],
  ["macro", "Macro and news"], ["scenario", "Scenario lab"], ["performance", "Performance"], ["health", "Reports and data"], ["settings", "Settings"]];

function route() {
  const [page = "today", arg] = location.hash.slice(1).split("/");
  return { page: page || "today", arg: arg ? decodeURIComponent(arg) : undefined };
}

// dark unless the light look was chosen on this device
const setTheme = (name: string) => { document.documentElement.dataset.theme = name; try { localStorage.setItem("theme", name); } catch { /* private window */ } };
try { setTheme(localStorage.getItem("theme") ?? "dark"); } catch { setTheme("dark"); }

function App() {
  const [{ page, arg }, set] = useState(route);
  const [more, setMore] = useState(false);
  useEffect(() => {
    const move = () => { set(route()); setMore(false); scrollTo(0, 0); };
    addEventListener("hashchange", move);
    return () => removeEventListener("hashchange", move);
  }, []);
  const [owner, setOwner] = useState(true);
  useEffect(() => { isOwner().then(setOwner, () => undefined); }, []);
  const screen = page === "stock" && arg ? <Stock symbol={arg} /> : page === "scenario" ? <Scenario symbol={arg} />
    : page === "chat" && onThisComputer ? <Chat symbol={arg} /> : page === "pairs" ? <Pairs /> : page === "industry" ? <IndustryList name={arg} /> : page === "strategies" ? <Strategies name={arg} /> : page === "buy" ? <Buy key={arg ?? ""} pick={arg} /> : page === "desks" ? <Desks /> : page === "portfolio" ? <Portfolio /> : page === "journal" ? <Journal />
    : page === "macro" ? <Macro /> : page === "performance" ? <Performance /> : page === "health" ? <Health />
    : page === "settings" ? <Settings /> : <Today />;
  return (
    <>
      <nav className={more ? "more" : ""}>
        <span className="brand">Trading<small>fake money practice</small></span>
        {MENU.map(([k, n], i) => <a key={k} href={`#${k}`} className={`${page === k ? "on" : ""} ${i > 4 ? "extra" : ""}`}><Icon name={k} /><span>{n}</span></a>)}
        <button className="more-button" onClick={() => setMore(!more)}><Icon name="more" /><span>More</span></button>
      </nav>
      <main className={owner ? "" : "viewer"}>{!owner && <p className="notice">View only: you can look at everything, but not change anything.</p>}<div className="top"><p className="fake">Fake money only</p><button className="theme" onClick={() => setTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light")}>◐ Light / dark</button></div>{screen}</main>
    </>
  );
}

function Gate() {
  const [signedIn, set] = useState<boolean | null>(cloud ? null : true);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!cloud) return;
    cloud.auth.getSession().then(({ data }) => set(!!data.session));
    const { data } = cloud.auth.onAuthStateChange((_e, session) => set(!!session));
    return () => data.subscription.unsubscribe();
  }, []);
  if (signedIn === null) return <p className="muted">Loading…</p>;
  if (signedIn) return <App />;
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const { error } = await cloud!.auth.signInWithPassword({ email: String(form.get("email")), password: String(form.get("password")) });
    setError(error?.message ?? "");
  };
  return (
    <form className="card login" onSubmit={submit}>
      <h1>Trading research</h1>
      <input name="email" type="email" placeholder="Email" autoComplete="username" required />
      <input name="password" type="password" placeholder="Password" autoComplete="current-password" required />
      <button>Sign in</button>
      {error && <p className="notice">{error}</p>}
    </form>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><Gate /></StrictMode>);
if ("serviceWorker" in navigator && import.meta.env.PROD) navigator.serviceWorker.register("/sw.js");
