/** Magenta supplies sessions; the deterministic helper owns task state and gates. */
import {execFileSync} from "node:child_process";
import {mkdir, writeFile} from "node:fs/promises";
import {existsSync, readFileSync, writeFileSync, renameSync, realpathSync, rmSync, rmdirSync} from "node:fs";
import {createHash, randomUUID} from "node:crypto";
import {dirname, join, resolve, basename} from "node:path";
import {fileURLToPath} from "node:url";
import {annotationPrompt} from "./annotation-prompts.mts";

const scripts = join(dirname(fileURLToPath(import.meta.url)), "skills/process-dataset/scripts");
const hash = (path: string) => createHash("sha256").update(readFileSync(path)).digest("hex");
export function contractHash(directory: string) {
  // The Python reader owns bundle membership and uses the same identity for checks,
  // recovery and publication. JSON's ASCII escaping also keeps Unicode paths stable.
  return execFileSync("python3", ["-c", "from ist_runtime.pipeline import contract_hash; import sys; print(contract_hash(sys.argv[1]))", directory],
    {encoding: "utf8", timeout: 120_000, stdio: ["ignore", "pipe", "pipe"]}).trim();
}
type HostState = {sessions: Record<string, string>; outputs: string[]};

function saveHost(task: string, state: HostState) {
  const file = join(task, "host.json");
  writeFileSync(file + ".tmp", JSON.stringify(state) + "\n");
  renameSync(file + ".tmp", file);
}

/** Called only after the host is disposed. Never remove an unfinished task or unrelated session. */
export function cleanupAnnotation(options: {root: string; workspace: string; task: string; keepTrace?: boolean}) {
  if (options.keepTrace) return false;
  const workspace = realpathSync(options.workspace), task = realpathSync(options.task), root = realpathSync(options.root);
  if (dirname(task) !== join(workspace, ".ist/tasks")) throw new Error("Cleanup requires a workspace annotation task");
  const state = JSON.parse(readFileSync(join(task, "state.json"), "utf8"));
  if (state.status !== "completed") return false;
  if (state.pipeline !== root || existsSync(join(root, ".ist-annotation-publish.json")) ||
      contractHash(root) !== state.published_sha256)
    throw new Error("Published contract changed; annotation evidence retained");
  const host: HostState = JSON.parse(readFileSync(join(task, "host.json"), "utf8"));
  // Validate the complete deletion set before removing anything.
  for (const output of host.outputs) {
    if (dirname(output) !== join(workspace, ".ist/sessions") || realpathSync(output) !== output ||
        JSON.parse(readFileSync(join(output, "task.json"), "utf8")).task !== task)
      throw new Error("Session ownership mismatch; annotation evidence retained");
  }
  for (const output of host.outputs) {
    rmSync(output, {recursive: true});
    for (const suffix of [".json", ".task.txt"])
      rmSync(join(workspace, ".ist/cache", basename(output) + suffix), {force: true});
  }
  rmSync(task, {recursive: true});
  for (const name of ["tasks", "sessions", "cache"]) {
    try { rmdirSync(join(workspace, ".ist", name)); }
    catch (error: any) { if (!["ENOTEMPTY", "EEXIST", "ENOENT"].includes(error.code)) throw error; }
  }
  return true;
}

export async function annotatePipeline(options: {
  root: string; output: string; workspace?: string; resume?: string; maxRounds?: number;
  version?: 2 | 3; maxAttempts?: number; maxTools?: number; maxSeconds?: number;
  prompt: (task: string) => Promise<void>;
  sessionFor: (role: string, previous?: string) => Promise<string>;
  onToolEnd?: (handler?: () => void) => void;
  feedback?: (message: string) => Promise<void>;
  recover?: (error: unknown, attempt: number) => Promise<boolean>;
  abort?: () => Promise<void>;
}) {
  const {root, output, prompt, sessionFor, maxRounds} = options;
  if (maxRounds !== undefined && (!Number.isSafeInteger(maxRounds) || maxRounds < 1))
    throw new Error("Annotation round budget must be a positive integer");
  const workspace = resolve(options.workspace ?? process.cwd());
  const tasks = join(workspace, ".ist/tasks");
  await mkdir(tasks, {recursive: true});
  const slug = basename(root).toLowerCase().replace(/[^a-z0-9]+/g, "-");
  const date = new Date().toISOString().slice(0, 10).replaceAll("-", "");
  const task = options.resume ? resolve(options.resume) : join(tasks, `annotate-${slug}-${date}-${randomUUID().slice(0, 8)}`);
  const version = options.resume ? (JSON.parse(readFileSync(join(task, "state.json"), "utf8")).version === 3 ? 3 : 2) : options.version ?? 3;
  const helper = join(scripts, version === 3 ? "annotation_v3.py" : "annotation.py");
  const invoke = (action: string, extra: string[] = []) => {
    try {
      return JSON.parse(execFileSync("python3", [helper, action, resolve(root), task, ...extra],
        {encoding: "utf8", timeout: 120_000, maxBuffer: 8 * 1024 * 1024, stdio: ["ignore", "pipe", "pipe"]}));
    } catch (error: any) {
      if (action === "check" && error.status === 1 && error.stdout) return JSON.parse(error.stdout);
      throw error;
    }
  };
  const budget = maxRounds === undefined ? [] : ["--max-rounds", String(maxRounds)];
  if (!options.resume) invoke("init", [...budget, ...(version === 3 ? [
    "--max-attempts", String(options.maxAttempts ?? 4), "--max-tools", String(options.maxTools ?? 800),
    "--max-seconds", String(options.maxSeconds ?? 4500)] : [])]);
  await writeFile(join(output, "task.json"), JSON.stringify({task}) + "\n", {flag: "wx"});
  const host: HostState = existsSync(join(task, "host.json"))
    ? JSON.parse(readFileSync(join(task, "host.json"), "utf8")) : {sessions: {}, outputs: []};
  if (!host.outputs.includes(output)) host.outputs.push(output);
  saveHost(task, host);
  let lastFeedback = "";
  let recoveries = 0;
  const extendedBudget = version === 3 ? [
    ["--max-attempts", options.maxAttempts], ["--max-tools", options.maxTools], ["--max-seconds", options.maxSeconds],
  ].flatMap(([name, value]) => value === undefined ? [] : [String(name), String(value)]) : [];
  for (;;) {
    const next = invoke("advance", [...budget, ...extendedBudget, "--session", output]);
    if (next.status !== "active") return next;
    const request = annotationPrompt(resolve(root), next);
    await writeFile(join(next.folder, "prompt.md"), request + "\n", {flag: "wx"});
    let feedbackError: unknown;
    let feedbackPending = Promise.resolve();
    let deadline: ReturnType<typeof setTimeout> | undefined;
    try {
      const role = next.handoff.session_key ?? next.handoff.next_action;
      host.sessions[role] = await sessionFor(role, host.sessions[role]);
      saveHost(task, host);
      let previousHash = "";
      let chargedAt = Date.now();
      const charge = (tools = 0) => {
        const now = Date.now();
        const result = invoke("usage", ["--tools", String(tools), "--seconds", String((now - chargedAt) / 1000)]);
        chargedAt = now;
        return result;
      };
      if (version === 3) deadline = setTimeout(() => {
        feedbackError = new Error("Annotation task time budget exhausted");
        void options.abort?.();
      }, Math.max(0, next.handoff.budget.max_seconds - next.handoff.usage.seconds) * 1000);
      options.onToolEnd?.(version !== 3 && role !== "write" ? undefined : () => {
        try {
          if (version === 3 && charge(1).exhausted) {
            feedbackError = new Error("Annotation task tool budget exhausted");
            void options.abort?.();
            return;
          }
          if (next.handoff.next_action === "review") return;
          // Draft indexes can be incomplete while a module is being authored.
          const current = version === 3 ? createHash("sha256").update(next.handoff.allowed_writes.map((name: string) => {
            const path = join(task, name); return existsSync(path) ? hash(path) : "";
          }).join("\n")).digest("hex") : contractHash(task);
          if (current === previousHash) return;
          previousHash = current;
          const check = invoke("check", ["--light"]);
          const signature = JSON.stringify(check.gaps);
          if (signature === lastFeedback) return;
          lastFeedback = signature;
          const message = JSON.stringify({scope: check.scope, contract_sha256: current,
            total_gaps: check.gaps.length, gaps: check.gaps.slice(0, 12),
            instruction: "Edit feedback only. Run the full check before returning; the host decides acceptance."});
          feedbackPending = feedbackPending.then(() => options.feedback?.(message)).catch(error => { feedbackError = error; });
        } catch (error) { feedbackError = error; }
      });
      try { await prompt(request); }
      finally { if (version === 3) charge(); }
      options.onToolEnd?.(undefined);
      await feedbackPending;
      if (feedbackError) throw feedbackError;
      invoke("finish");
    } catch (error) {
      options.onToolEnd?.(undefined);
      await feedbackPending;
      error = feedbackError ?? error;
      invoke("interrupt", ["--error", String(error)]);
      // Resume through the same gates and role session. Completed edits survive;
      // every interrupted invocation still consumes the original round budget.
      if (recoveries < 2 && await options.recover?.(error, recoveries + 1)) {
        recoveries++;
        continue;
      }
      throw error;
    } finally {
      if (deadline) clearTimeout(deadline);
      options.onToolEnd?.(undefined);
      await feedbackPending;
    }
  }
}
