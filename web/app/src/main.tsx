import { StrictMode, useEffect, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { cloud } from "./data.ts";
import { Desks, Health, Journal, Macro, Performance, Portfolio, Scenario, Settings, Stock, Strategies, Today } from "./screens.tsx";
import "./style.css";

const MENU = [["today", "Today"], ["strategies", "Strategies"], ["desks", "Desks"], ["portfolio", "Portfolio"], ["journal", "Journal"],
  ["macro", "Macro and news"], ["scenario", "Scenario lab"], ["performance", "Performance"], ["health", "Reports and data"], ["settings", "Settings"]];

function route() {
  const [page = "today", arg] = location.hash.slice(1).split("/");
  return { page: page || "today", arg: arg ? decodeURIComponent(arg) : undefined };
}

function App() {
  const [{ page, arg }, set] = useState(route);
  const [more, setMore] = useState(false);
  useEffect(() => {
    const move = () => { set(route()); setMore(false); scrollTo(0, 0); };
    addEventListener("hashchange", move);
    return () => removeEventListener("hashchange", move);
  }, []);
  const screen = page === "stock" && arg ? <Stock symbol={arg} /> : page === "scenario" ? <Scenario symbol={arg} />
    : page === "strategies" ? <Strategies name={arg} /> : page === "desks" ? <Desks /> : page === "portfolio" ? <Portfolio /> : page === "journal" ? <Journal />
    : page === "macro" ? <Macro /> : page === "performance" ? <Performance /> : page === "health" ? <Health />
    : page === "settings" ? <Settings /> : <Today />;
  return (
    <>
      <nav className={more ? "more" : ""}>
        {MENU.map(([k, n], i) => <a key={k} href={`#${k}`} className={`${page === k ? "on" : ""} ${i > 3 ? "extra" : ""}`}>{n}</a>)}
        <button className="more-button" onClick={() => setMore(!more)}>More</button>
      </nav>
      <main><p className="fake">Fake money only</p>{screen}</main>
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
