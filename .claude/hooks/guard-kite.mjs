// PreToolUse guard: decides whether a shell command may run. It never runs the command.
// Exit 2 blocks the command and shows the reason. Exit 0 leaves it to the normal permission prompt.
//
// It works from an allowlist: a kite command that is not known to be read-only is blocked.
// It reads command text, so it cannot see inside scripts or programs. It lowers risk; it is
// not a guarantee. engine/kite (Phase 1) is the second layer.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const ALLOWED = {
  doctor: null, // null: no subcommand
  portfolio: ["holdings", "positions", "summary"],
  user: ["margins"],
  market: ["ltp", "ohlc", "quote", "search", "resolve"],
  historical: ["candles"],
  stream: ["ticks"],
  margins: ["charges"],
};

// Command groups that can write, sign in or show secrets, with their aliases.
const FORBIDDEN =
  /(?:^|[\s\/;|&(){}=])kite(?:\.exe)?(?:\s+--?[\w-]+(?:=\S+)?)*\s+(?:auth|orders?|gtts?|alerts?|watchlists?|mf|mutual-funds|request|api|config|tui|upgrade|(?:portfolio|pf)\s+(?:convert|authorise))(?=$|[\s;|&(){}])/;

// Programs that only show or store text, so "kite" in their arguments is not a kite command.
const TEXT_ONLY = new Set(["ls", "cat", "head", "tail", "wc", "grep", "rg", "git", "mkdir", "cp", "mv", "diff",
  "dir", "type", "get-content", "get-childitem", "select-string", "test-path"]);

function normalise(command) {
  return command
    .replace(/[\\`^]\r?\n/g, " ") // line continuations
    .replace(/(["'])\1/g, "") // empty quotes inside a word: ki""te
    .replace(/(\w)["'](?=\w)/g, "$1") // quotes inside a word: ki"t"e
    .toLowerCase();
}

function checkInvocations(text) {
  for (const segment of text.split(/[;|&\n\r(){}]+/)) {
    const words = segment.trim().split(/\s+/).filter(Boolean);
    if (words.length === 0 || TEXT_ONLY.has(words[0])) continue;
    for (let i = 0; i < words.length; i++) {
      if (!/(?:^|\/)kite(?:\.exe)?$/.test(words[i])) continue;
      if (/(?:^|\/)(?:engine|tests)\/kite$/.test(words[i])) continue; // this project's own folders
      const args = words.slice(i + 1);
      if (args.length === 1 && ["--version", "-v", "--help", "-h"].includes(args[0])) continue;
      const rest = args.filter((a) => a !== "--json");
      const [group, sub] = rest;
      if (!(group in ALLOWED) || !Object.hasOwn(ALLOWED, group)) {
        return `"kite ${group ?? ""}" is not on the read-only list.`;
      }
      if (ALLOWED[group] && !ALLOWED[group].includes(sub)) {
        return `"kite ${group} ${sub ?? ""}" is not on the read-only list.`;
      }
      if (rest.some((a) => a.startsWith("--config"))) return "--config is not allowed with kite.";
    }
  }
  return null;
}

/** Returns the reason to block, or null to allow. */
export function check(command) {
  const base = normalise(command);
  if (base.includes("--confirm")) return "--confirm can send a live order to Zerodha.";
  if (/kite_(?:access_token|api_key|api_root|config)\b/.test(base)) return "Kite credentials and overrides are off limits.";
  if (/kite/.test(base) && /config\.json/.test(base)) return "Kite's config.json holds the login token.";
  if (/api\.kite\.trade|kite\.zerodha\.com/.test(base)) return "Kite's web API must not be called directly.";

  // Backslash is a path separator on Windows and an escape in bash, so check both readings.
  for (const reading of [base.replace(/\\/g, "/"), base.replace(/\\/g, "")]) {
    // Quotes, commas and brackets become spaces, which also exposes ["kite","orders","place"].
    const text = reading.replace(/["'`,\[\]]/g, " ").replace(/\$(?=\()/g, " ");
    if (FORBIDDEN.test(text)) return "This kite command can trade, sign in, or show account secrets.";
    const reason = checkInvocations(text);
    if (reason) return reason;
  }
  return null;
}

function main() {
  let reason;
  try {
    const command = JSON.parse(readFileSync(0, "utf8")).tool_input?.command;
    // Monitor can watch a socket instead of running a command.
    reason = command === undefined ? null : check(String(command));
  } catch {
    reason = "The guard could not read this command, so it was blocked.";
  }
  if (reason) {
    process.stderr.write(`Blocked by the trading guardrail: ${reason}\n`);
    process.exit(2);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) main();
