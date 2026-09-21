/** Run a real Magenta model session with the local iST package and durable JSONL. */
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { subscribe, unsubscribe } from "node:diagnostics_channel";
import { appendFileSync, existsSync, readFileSync, writeFileSync, renameSync } from "node:fs";
import { mkdir, readFile, writeFile, readdir } from "node:fs/promises";
import { resolve, join, relative, isAbsolute } from "node:path";
import { homedir } from "node:os";
import { pathToFileURL } from "node:url";
import { installation, packagesRoot, hostRoot, sandboxDescriptor, agentProfile, loadAgentResources } from "./magenta-paths.mts";
import { annotationBudget } from "./annotation-budget.mjs";

if (!process.env.SLURM_JOB_ID) throw new Error("Run inside a Slurm allocation");
const [taskFile, outputDirectory, explicitResume] = process.argv.slice(2);
const interactive = taskFile === "--interactive";
const profile = await agentProfile();
const annotationRoot = process.env.IST_ANNOTATION_ROOT;
if (annotationRoot && (profile.role !== "processing" || interactive))
  throw new Error("Source annotation is a Processing batch task");
const annotationLimits = annotationRoot ? annotationBudget({resume: process.env.IST_ANNOTATION_RESUME}) : undefined;
// Long annotation jobs must tolerate short provider/network outages within the
// same model turn, before falling back to the coordinator's checkpoint recovery.
const modelRetry = {enabled: true, maxRetries: annotationRoot ? 6 : 1,
  baseDelayMs: annotationRoot ? 5_000 : 2_000};
const workspace = process.env.IST_WORKSPACE ? resolve(process.env.IST_WORKSPACE) : undefined;
const inside = (base: string, path: string) => { const r = relative(base, resolve(path)); return !isAbsolute(r) && r !== ".." && !r.startsWith("../"); };
// Annotation owns fresh task sessions; never consume or replace the user's
// long-running processing conversation and its old compacted task state.
const pointer = workspace && !annotationRoot ? join(workspace, ".ist", profile.sessionPointer) : undefined;
let resumeFile = explicitResume;
if (explicitResume) throw new Error("Resume through the selected agent's workspace pointer");
if (pointer && existsSync(pointer)) {
  const saved = JSON.parse(readFileSync(pointer, "utf8"));
  if (saved.role !== profile.role) throw new Error("Session pointer belongs to another iST agent");
  resumeFile = saved.session_file;
}
if (resumeFile && workspace && !inside(join(workspace, ".ist/sessions"), resumeFile))
  throw new Error("Session pointer escapes this workspace");
if (!taskFile || !outputDirectory) throw new Error("Usage: run-agent-session.mts TASK.txt NEW_OUTPUT_DIRECTORY [SESSION.jsonl]");
const cwd = process.cwd();
const output = resolve(outputDirectory);
await mkdir(output);
const agentDir = join(output, "agent");
await mkdir(agentDir);
process.env.MAGENTA_CODING_AGENT_DIR = agentDir;
const host = hostRoot;
const load = (p: string) => import(pathToFileURL(join(host, p)).href);
const receipt: Record<string, any> = {
  status: "running", model_invoked: false, agent: profile.role, job_id: process.env.SLURM_JOB_ID,
  host_commit: execFileSync("git", ["-C", host, "rev-parse", "HEAD"], {encoding: "utf8"}).trim(),
  started_at: new Date().toISOString(), resumed_from: resumeFile ? resolve(resumeFile) : null,
  package_files: {}, calls: [], assistant_turns: 0, image_reads: [], model_errors: [],
  annotation_limits: annotationLimits,
  model_retry: modelRetry,
};
let session: any;
let loader: any;
let hostRuntime: any;
let observe: ((session: any) => void) | undefined;
let annotationAfterTool: (() => void) | undefined;
function persist() {
  if (!existsSync(output)) return; // Successful annotation may already have pruned its private trace.
  const file = session?.sessionFile;
  if (pointer && file && existsSync(file)) {
    if (!inside(join(workspace!, ".ist/sessions"), file)) throw new Error("Session escaped workspace storage");
    const temporary = pointer + ".tmp";
    writeFileSync(temporary, JSON.stringify({role: profile.role, session_file: file}) + "\n");
    renameSync(temporary, pointer);
  }
  receipt.session_file = file ?? receipt.session_file;
  writeFileSync(join(output, "receipt.json"), JSON.stringify(receipt, null, 2) + "\n");
}
// Native interactive shutdown exits the process after disposing its runtime.
process.on("exit", () => {
  receipt.finished_at = new Date().toISOString();
  if (interactive && !receipt.error) {
    receipt.status = "session_closed";
    process.stdout.write(`Resume this workspace with: ist ${profile.role}\n`);
  }
  persist();
});
let finalText = "";
let abortTimer: ReturnType<typeof setTimeout> | undefined;
const log = (record: unknown) => appendFileSync(join(output, "events.jsonl"), JSON.stringify(record) + "\n");
// Fetch flattens body failures to "terminated". Retain transport metadata before
// that happens, without copying URLs, headers, request bodies or socket objects.
// Fallbacks can cancel individual requests; invocation failure is decided by the
// terminal model event, independently of these low-level observations.
const requests = new WeakMap<object, {started: number; host: string; status?: number}>();
const transportObservers: Record<string, (event: any) => void> = {
  "undici:request:create": ({request}) => {
    try { requests.set(request, {started: Date.now(), host: new URL(String(request.origin)).hostname}); }
    catch { /* A diagnostic must never interrupt the request. */ }
  },
  "undici:request:headers": ({request, response}) => {
    const record = requests.get(request);
    if (record) record.status = response.statusCode;
  },
  "undici:request:error": ({request, error}) => {
    const record = requests.get(request);
    const causes = [];
    for (let cause = error; cause && causes.length < 4; cause = cause.cause) {
      causes.push({name: /^[A-Za-z]+$/.test(cause.name) ? cause.name : "Error",
        code: typeof cause.code === "string" && /^[A-Z][A-Z_0-9]+$/.test(cause.code) ? cause.code : undefined,
        reason: cause.message === "other side closed" ? "other side closed" : undefined});
    }
    const event = {event: "transport_error", time: new Date().toISOString(), host: record?.host,
      status: record?.status, elapsed_ms: record ? Date.now() - record.started : undefined, causes};
    (receipt.transport_errors ??= []).push(event);
    log(event);
    if (!interactive) process.stdout.write(JSON.stringify(event) + "\n");
    persist();
  },
};
for (const [name, handler] of Object.entries(transportObservers)) subscribe(name, handler);
try {
  async function fingerprint(directory: string) {
    for (const entry of await readdir(directory, {withFileTypes: true})) {
      const path = join(directory, entry.name);
      if (entry.isDirectory()) await fingerprint(path);
      else receipt.package_files[path.slice(installation.length + 1)] = createHash("sha256").update(await readFile(path)).digest("hex");
    }
  }
  await fingerprint(join(packagesRoot, "iST"));
  receipt.launcher_sha256 = createHash("sha256").update(await readFile(new URL(import.meta.url))).digest("hex");
  if (annotationLimits) receipt.budget_helper_sha256 = createHash("sha256")
    .update(await readFile(new URL("./annotation-budget.mjs", import.meta.url))).digest("hex");
  if (resumeFile) {
    const previous = await readFile(resolve(resumeFile));
    await writeFile(join(output, "session-before-resume.jsonl"), previous, {flag: "wx"});
    receipt.resumed_session_sha256 = createHash("sha256").update(previous).digest("hex");
  }
  const [{createAgentSessionForHost}, {AuthStorage}, {ModelRuntime}, {ModelRegistry},
    {SessionManager}, {SettingsManager}, {loadExternalAuth},
    {createMagentaCredentialStore}, {createAgentSessionRuntime}, {InteractiveMode},
    {isRetryableAssistantError}, {isContextOverflow}] = await Promise.all([
      "pi/coding-agent/src/core/sdk.ts", "pi/coding-agent/src/core/auth-storage.ts",
      "pi/coding-agent/src/core/model-runtime.ts", "pi/coding-agent/src/core/model-registry.ts",
      "pi/coding-agent/src/core/session-manager.ts", "pi/coding-agent/src/core/settings-manager.ts",
      "pi/coding-agent/src/core/external-auth-loader.ts",
      "pi/coding-agent/src/core/external-credential-adapter.ts",
      "pi/coding-agent/src/core/agent-session-runtime.ts",
      "pi/coding-agent/src/modes/interactive/interactive-mode.ts",
      "pi/ai/src/utils/retry.ts", "pi/ai/src/utils/overflow.ts",
    ].map(load));
  const provider = process.env.IST_MODEL_PROVIDER ?? "anthropic";
  const authStorage = AuthStorage.inMemory();
  if (provider === "openai-codex") {
    // Reuse the user's existing Codex login only with this explicitly selected
    // provider. Keep access in memory; never copy or rotate shared refresh tokens.
    const source = resolve(process.env.IST_CODEX_AUTH_FILE ?? join(homedir(), ".codex/auth.json"));
    const saved = JSON.parse(await readFile(source, "utf8"));
    const token = saved.auth_mode === "chatgpt" ? saved.tokens?.access_token : undefined;
    if (typeof token !== "string") throw new Error("No ChatGPT login at IST_CODEX_AUTH_FILE; sign in with Codex first");
    const claims = JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString("utf8"));
    if (typeof claims.exp !== "number" || claims.exp * 1000 <= Date.now() + 60_000)
      throw new Error("Codex login is expired or about to expire; refresh it in Codex before starting this session");
    authStorage.set(provider, {type: "oauth", access: token, refresh: "",
      expires: claims.exp * 1000, accountId: saved.tokens.account_id});
    receipt.authentication = "Existing Codex ChatGPT access, memory only; shared credentials not modified";
  }
  const runtime = await ModelRuntime.create({credentials: createMagentaCredentialStore(authStorage),
    modelsPath: null, allowModelNetwork: false});
  const external = loadExternalAuth().find((c: any) => c.provider === provider);
  const modelId = process.env.IST_MODEL_ID ?? external?.model;
  if (!modelId) throw new Error("Set IST_MODEL_PROVIDER and IST_MODEL_ID, with authentication configured in Magenta");
  let model = runtime.getModel(provider, modelId);
  if (!model && provider === "anthropic" && external?.baseUrl) {
    // The existing Claude-compatible endpoint names a non-catalog model. Keep
    // credentials in Magenta's read-only adapter; register only public metadata.
    runtime.registerProvider(provider, {api: "anthropic-messages", baseUrl: external.baseUrl,
      models: [{id: modelId, name: modelId, reasoning: true, input: ["text"],
        contextWindow: 131072, maxTokens: 8192,
        cost: {input: 0, output: 0, cacheRead: 0, cacheWrite: 0}}]});
    model = runtime.getModel(provider, modelId);
    receipt.model_metadata = "Conservative local limits; text only; pricing unknown (zero catalog placeholders are not a free-usage claim)";
  }
  if (!model) throw new Error(`Model is absent from Magenta's catalog: ${provider}/${modelId}`);
  if (process.env.IST_CONTEXT_WINDOW) {
    const contextWindow = Number(process.env.IST_CONTEXT_WINDOW);
    const ceiling = model.maxContextWindow ?? model.contextWindow;
    if (!Number.isSafeInteger(contextWindow) || contextWindow <= 0 || contextWindow > ceiling)
      throw new Error(`IST_CONTEXT_WINDOW must be a positive integer at most ${ceiling} for ${provider}/${modelId}`);
    // Use the native registry so new/resumed sessions and request budgeting share
    // the same active window. Preserve every other model and the existing route.
    runtime.registerProvider(provider, {models: runtime.getModels(provider).map((item: any) =>
      item.id === modelId ? {...item, contextWindow} : item)});
    model = runtime.getModel(provider, modelId)!;
  }
  const requireVision = process.env.IST_REQUIRE_VISION === "1";
  receipt.vision = {required: requireVision, model_supports_images: model.input.includes("image"),
    scope: "Image attachment delivery is audited; scientific visual accuracy requires separate validation"};
  if (requireVision && !model.input.includes("image")) throw new Error("Selected model declares text-only input; visual review cannot start");
  const descriptorPath = await sandboxDescriptor(output);
  const factory = async (options: any) => {
    if (options.cwd !== cwd || (workspace && !inside(join(workspace, ".ist/sessions"), options.sessionManager.getSessionDir())))
      throw new Error("Start ist in the other workspace to change experiments");
    const {sessionManager: manager} = options;
    const settingsManager = SettingsManager.inMemory({compaction: {enabled: true}, retry: modelRetry});
    const resources = await loadAgentResources({cwd, agentDir, output, descriptorPath, settingsManager, profile});
    loader = resources.loader;
    receipt.assembly_diagnostics = resources.diagnostics;
    const modelRegistry = new ModelRegistry(runtime);
    const created = await createAgentSessionForHost({cwd, agentDir, authStorage, modelRuntime: runtime,
      modelRegistry, model, thinkingLevel: process.env.IST_THINKING_LEVEL ?? "high",
      anthropicCacheAffinity: "off", sshRelayMode: "off", settingsManager, resourceLoader: loader,
      sessionManager: manager, sessionStartEvent: options.sessionStartEvent, tools: profile.tools,
      capabilityPolicy: profile.capabilityPolicy,
    }, {executionHost: options.executionHost, deferExecutionHostActivation: true});
    session = created.session;
    observe?.(session);
    receipt.model = {provider, id: modelId, input: model.input, effective_thinking_level: session.thinkingLevel,
      context_window: session.model.contextWindow, max_context_window: session.model.maxContextWindow,
      max_output_tokens: session.model.maxTokens};
    receipt.tools = session.getActiveToolNames();
    receipt.skills = loader.getSkills().skills.map((s: any) => ({name: s.name, filePath: s.filePath}));
    receipt.session_file = manager.getSessionFile();
    return {...created, services: {cwd, agentDir, authStorage, settingsManager, modelRegistry,
      modelRuntime: runtime, resourceLoader: loader, diagnostics: []}, diagnostics: []};
  };
  const manager = resumeFile ? SessionManager.open(resolve(resumeFile)) : SessionManager.create(cwd, join(output, "sessions"));
  if (manager.getCwd() !== cwd) throw new Error("Saved session belongs to another working directory");
  hostRuntime = await createAgentSessionRuntime(factory, {cwd, agentDir, sessionManager: manager});
  const task = interactive ? "" : await readFile(taskFile, "utf8");
  if (!interactive) await writeFile(join(output, "task.txt"), task, {flag: "wx"});
  const stopAfterSubmit = process.env.IST_PAUSE_AFTER_SUBMIT === "1";
  let pauseRequested = false;
  let lastStreamPersist = 0;
  observe = (active: any) => active.subscribe((event: any) => {
    if (event.type === "message_update") {
      receipt.stream = {updated_at: new Date().toISOString(), event: event.assistantMessageEvent?.type};
      if (Date.now() - lastStreamPersist >= 5_000) { lastStreamPersist = Date.now(); persist(); }
    } else if (event.type === "auto_retry_start" || event.type === "auto_retry_end") {
      const retry = {event: event.type, time: new Date().toISOString(), attempt: event.attempt,
        max_attempts: event.maxAttempts, delay_ms: event.delayMs, success: event.success};
      (receipt.retries ??= []).push(retry);
      log(retry);
      persist();
    }
    if (event.type === "tool_execution_start") {
      // Native JSONL is the full transcript. Annotation receipts/events are indexes,
      // not additional copies of every source read and generated YAML body.
      const args = annotationRoot ? {path: event.args?.path,
        sha256: createHash("sha256").update(JSON.stringify(event.args ?? {})).digest("hex")} : event.args;
      receipt.calls.push({id: event.toolCallId, tool: event.toolName, arguments: args});
      log({time: new Date().toISOString(), ...event, args});
      if (!interactive) process.stdout.write(JSON.stringify({event: event.type, tool: event.toolName, arguments: args}) + "\n");
      const callLimit = annotationLimits?.max_tools ?? 150;
      if (receipt.calls.length > callLimit) { receipt.limit_reached = `${callLimit} tool calls`; void session.abort(); }
    } else if (event.type === "tool_execution_end") {
      const call = receipt.calls.find((c: any) => c.id === event.toolCallId);
      // Native sessions retain actual image blocks. Keep compact audit logs free
      // of repeated base64; distinguish produced images from successful reads.
      const result = {...event.result, content: event.result?.content?.map((block: any) => {
        if (block.type !== "image") return block;
        const data = Buffer.from(block.data, "base64");
        const image = {type: "image", mimeType: block.mimeType, bytes: data.length,
          sha256: createHash("sha256").update(data).digest("hex")};
        if (!event.isError) receipt.image_reads.push({tool_call_id: event.toolCallId,
          path: call?.arguments?.path, ...image});
        return image;
      })};
      const loggedResult = annotationRoot ? {
        sha256: createHash("sha256").update(JSON.stringify(result)).digest("hex"),
        content_types: result.content?.map((block: any) => block.type)} : result;
      log({time: new Date().toISOString(), ...event, result: loggedResult});
      if (call) { call.result = loggedResult; call.is_error = event.isError; }
      if (annotationRoot) annotationAfterTool?.();
      if (stopAfterSubmit && event.toolName === "ist_submit" && !event.isError && !pauseRequested) {
        pauseRequested = true;
        // Native abort after the submission result is durable; numerical Slurm
        // jobs outlive the model session and must be recovered by run ID.
        void session.abort();
      }
    } else if (event.type === "message_end" && event.message.role === "assistant") {
      receipt.model_invoked = true;
      receipt.assistant_turns++;
      const message = event.message;
      receipt.last_stop_reason = message.stopReason;
      finalText = message.content.filter((c: any) => c.type === "text").map((c: any) => c.text).join("\n");
      log({event: "assistant_end", time: new Date().toISOString(), provider: message.provider, model: message.model, stop_reason: message.stopReason,
        usage: message.usage, text: message.content.filter((c: any) => c.type === "text").map((c: any) => c.text).join("\n")});
      if (message.stopReason === "error") {
        receipt.model_error = message.errorMessage;
        receipt.model_retryable = isRetryableAssistantError(message) &&
          !isContextOverflow(message, session.model.contextWindow) &&
          !/usage[ _-]limit|quota|billing|payment|unauthori[sz]ed|forbidden|\b(?:401|403)\b|(?:invalid|expired).*(?:key|token)/i.test(message.errorMessage ?? "");
        receipt.model_errors.push({time: new Date().toISOString(), error: message.errorMessage});
      } else if (message.stopReason === "stop") {
        // A provider retry can recover inside the same session. Keep its error
        // history, but judge the session by its terminal response.
        delete receipt.model_error;
        delete receipt.model_retryable;
      }
    }
    if (event.type === "message_end" || event.type === "tool_execution_end") persist();
  });
  observe(session);
  if (interactive) {
    receipt.status = "interactive";
    persist();
    await new InteractiveMode(hostRuntime).run();
  } else {
    const seconds = annotationLimits?.host_seconds ?? 45 * 60;
    abortTimer = setTimeout(() => { receipt.limit_reached = `${seconds} second session deadline`; void session.abort(); }, seconds * 1000);
    if (annotationRoot) {
      const {annotatePipeline} = await import("../packages/iST/agents/processing/annotation.mts");
      let initialSessionAvailable = true;
      receipt.annotation = await annotatePipeline({root: annotationRoot, output, workspace, resume: process.env.IST_ANNOTATION_RESUME,
        maxRounds: process.env.IST_ANNOTATION_MAX_ROUNDS ? Number(process.env.IST_ANNOTATION_MAX_ROUNDS) : undefined,
        maxAttempts: process.env.IST_ANNOTATION_MAX_ATTEMPTS ? Number(process.env.IST_ANNOTATION_MAX_ATTEMPTS) : undefined,
        maxTools: process.env.IST_ANNOTATION_MAX_TOOLS ? Number(process.env.IST_ANNOTATION_MAX_TOOLS) : undefined,
        maxSeconds: process.env.IST_ANNOTATION_MAX_SECONDS ? Number(process.env.IST_ANNOTATION_MAX_SECONDS) : undefined,
        abort: async () => { await session.abort(); },
        prompt: async (task: string) => {
          if (receipt.limit_reached) throw new Error(receipt.limit_reached);
          await session.prompt(task);
          if (receipt.limit_reached) throw new Error(receipt.limit_reached);
          if (receipt.model_error) throw Object.assign(new Error(receipt.model_error),
            {annotationTransient: receipt.model_retryable === true});
          if (receipt.last_stop_reason !== "stop") throw new Error("Annotation model turn did not complete");
        },
        recover: async (error: any, attempt: number) => {
          if (error?.annotationTransient !== true || receipt.limit_reached) return false;
          const event = {event: "annotation_recovery", time: new Date().toISOString(), attempt, error: String(error)};
          (receipt.recoveries ??= []).push(event);
          log(event);
          process.stdout.write(JSON.stringify(event) + "\n");
          persist();
          await new Promise(resolve => setTimeout(resolve, 2_000 * attempt));
          return !receipt.limit_reached;
        },
        sessionFor: async (_role, previous) => {
          if (previous && !inside(join(workspace!, ".ist/sessions"), previous))
            throw new Error("Annotation session escaped its workspace");
          if (previous && existsSync(previous)) {
            if (session.sessionFile !== previous && (await hostRuntime.switchSession(previous)).cancelled)
              throw new Error("Annotation session resumption was cancelled");
          } else if (!initialSessionAvailable && (await hostRuntime.newSession()).cancelled) {
            throw new Error("New annotation session was cancelled");
          }
          initialSessionAvailable = false;
          return session.sessionFile;
        },
        onToolEnd: handler => { annotationAfterTool = handler; },
        feedback: message => session.sendCustomMessage({customType: "ist-annotation-check", content: message, display: true},
          {deliverAs: "steer", triggerTurn: false})});
    } else {
      await session.prompt(`Session capability: image input ${model.input.includes("image") ? "supported" : "unavailable"}. ` +
        "Only claim visual observations after a successful image read. Rendered images and numerical QC alone are not visual review.\n\n" + task);
    }
    receipt.status = pauseRequested ? "paused_after_submission" : receipt.limit_reached ? "failed" :
      receipt.annotation ? receipt.annotation.status : receipt.model_error ? "failed" :
        receipt.last_stop_reason === "stop" ? "completed" : "incomplete";
    if (receipt.status === "completed" && receipt.annotation) {
      // Recovery can accept a fully saved review without another model response.
      // Preserve error history while the deterministic task result owns success.
      delete receipt.model_error;
      delete receipt.model_retryable;
    }
    if (requireVision && receipt.status === "completed" && receipt.image_reads.length === 0) {
      receipt.status = "failed";
      receipt.error = "Visual session ended without a successful image read";
    }
    receipt.session_file = session.sessionFile;
    if (!["completed", "paused_after_submission"].includes(receipt.status)) process.exitCode = 1;
  }
} catch (error) {
  receipt.status = "failed";
  receipt.error = String(error);
  process.stderr.write(String(error) + "\n");
  process.exitCode = 1;
} finally {
  annotationAfterTool = undefined;
  if (abortTimer) clearTimeout(abortTimer);
  await hostRuntime?.dispose();
  await loader?.dispose();
  for (const [name, handler] of Object.entries(transportObservers)) unsubscribe(name, handler);
  receipt.finished_at = new Date().toISOString();
  if (finalText) await writeFile(join(output, "answer.md"), finalText + "\n", {flag: "wx"});
  persist();
  if (annotationRoot && receipt.status === "completed" && receipt.annotation?.status === "completed") {
    try {
      const {cleanupAnnotation} = await import("../packages/iST/agents/processing/annotation.mts");
      receipt.trace_removed = cleanupAnnotation({root: annotationRoot, workspace: workspace!, task: receipt.annotation.task,
        keepTrace: process.env.IST_ANNOTATION_KEEP_TRACE === "1"});
    } catch (error) {
      receipt.cleanup_error = String(error);
      process.stderr.write(`Contract saved; trace cleanup needs attention: ${String(error)}\n`);
    }
    persist();
  }
  process.stdout.write(JSON.stringify({status: receipt.status, model: receipt.model, calls: receipt.calls.length,
    rounds: receipt.annotation?.rounds,
    ...(receipt.trace_removed ? {pipeline: receipt.annotation.published, execution: receipt.annotation.execution,
      trace_removed: true} : {session_file: receipt.session_file}),
    error: receipt.error ?? receipt.model_error, cleanup_error: receipt.cleanup_error}) + "\n");
}
