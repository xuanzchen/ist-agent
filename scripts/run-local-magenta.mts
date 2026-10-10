/** Invoke installed iST tools through Magenta's production HCP assembly. No model call. */
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { readFile, writeFile, mkdir, readdir } from "node:fs/promises";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";
import { installation, packagesRoot, hostRoot, sandboxDescriptor, agentProfile, loadAgentResources } from "./magenta-paths.mts";

if (!process.env.SLURM_JOB_ID) throw new Error("Run this host in a Slurm allocation");
const repoRoot = process.cwd();

const [requestsFile, outputDirectory] = process.argv.slice(2);
if (!requestsFile || !outputDirectory) throw new Error("Usage: run-local-magenta.mts REQUESTS.json NEW_OUTPUT_DIRECTORY");
const outputRoot = resolve(outputDirectory);
await mkdir(outputRoot); // Existing evidence must never be overwritten.
const profile = await agentProfile();
const receipt: Record<string, any> = { status: "failed", model_invoked: false, agent: profile.role,
  job_id: process.env.SLURM_JOB_ID, host_commit: execFileSync("git", ["-C", hostRoot, "rev-parse", "HEAD"], {encoding: "utf8"}).trim(),
  package_files: {}, calls: [] };
let loader: any;
let agentSession: any;
try {
  async function fingerprint(directory: string) {
    for (const entry of await readdir(directory, {withFileTypes: true})) {
      const path = join(directory, entry.name);
      if (entry.isDirectory()) await fingerprint(path);
      else receipt.package_files[path.slice(installation.length + 1)] = createHash("sha256").update(await readFile(path)).digest("hex");
    }
  }
  await fingerprint(join(packagesRoot, "iST"));
  const agentDir = join(outputRoot, "agent");
  await mkdir(agentDir);
  process.env.MAGENTA_CODING_AGENT_DIR = agentDir;
  const resources = await loadAgentResources({cwd: repoRoot, agentDir, output: outputRoot,
    descriptorPath: await sandboxDescriptor(outputRoot), profile});
  loader = resources.loader;
  // Application tools are assembled by the SDK, after resource loading. Create
  // a real session without credentials or prompt; no inference request is made.
  const [{createAgentSessionForHost}, {AuthStorage}, {ModelRuntime}, {createMagentaCredentialStore},
    {SettingsManager}, {SessionManager}] = await Promise.all([
      "sdk.ts", "auth-storage.ts", "model-runtime.ts", "external-credential-adapter.ts",
      "settings-manager.ts", "session-manager.ts",
    ].map(path => import(pathToFileURL(join(hostRoot, "pi/coding-agent/src/core", path)).href)));
  const authStorage = AuthStorage.inMemory();
  const modelRuntime = await ModelRuntime.create({credentials: createMagentaCredentialStore(authStorage),
    modelsPath: null, allowModelNetwork: false});
  const model = modelRuntime.getModel("openai-codex", "gpt-5.6-sol");
  if (!model) throw new Error("Test model metadata is absent from the local Magenta catalog");
  const sessionManager = SessionManager.inMemory(repoRoot);
  const created = await createAgentSessionForHost({cwd: repoRoot, agentDir, authStorage,
    modelRuntime, model, thinkingLevel: "medium", resourceLoader: loader,
    settingsManager: SettingsManager.inMemory({}), sessionManager,
    tools: profile.tools, capabilityPolicy: profile.capabilityPolicy,
    anthropicCacheAffinity: "off", sshRelayMode: "off"});
  agentSession = created.session;
  const hcp = loader.HcpClientgetsession();
  receipt.diagnostics = [...resources.diagnostics, ...loader.getSkills().diagnostics];
  receipt.addresses = hcp.addresses();
  receipt.tools = agentSession.getActiveToolNames();
  if (JSON.stringify([...receipt.tools].sort()) !== JSON.stringify([...profile.tools].sort()))
    throw new Error("SDK active tools differ from the selected role");
  let locked = false;
  try { agentSession.setActiveToolsByName([...profile.tools, "web-search"]); }
  catch { locked = true; }
  if (!locked) throw new Error("Specialist tool selection can be changed at runtime");
  receipt.tool_selection_locked = true;
  receipt.session_pointer = profile.sessionPointer;
  receipt.skills = loader.getSkills().skills.map((s: any) => ({name: s.name, filePath: s.filePath}));
  // The processor has its own skill; building and optimizing have none until their redesign.
  const expected = profile.role === "processing" ? ["ist-process-dataset", "research-orchestration"] : ["research-orchestration"];
  if (JSON.stringify(receipt.skills.map((s: any) => s.name).sort()) !== JSON.stringify(expected.sort()))
    throw new Error("Incorrect specialist skill selection");
  // The role's instructions reach the final system prompt, from the package or from the role's AGENT.md.
  if (!agentSession.systemPrompt.includes(profile.role === "processing" ? "iST processing agent" : profile.role)) throw new Error("Missing agent instructions");
  for (const name of profile.tools) {
    if (!hcp.resolveInstance(`tool:${name}`)?.execute) throw new Error("Missing selected tool: " + name);
  }
  if (receipt.diagnostics.some((d: any) => d.type === "error")) throw new Error("HCP assembly reported errors");
  for (const call of JSON.parse(await readFile(requestsFile, "utf8"))) {
    if (!profile.tools.includes(call.tool)) throw new Error("Tool is unavailable to this agent: " + call.tool);
    const tool = hcp.resolveInstance(`tool:${call.tool}`);
    if (!tool?.execute) throw new Error(`Missing assembled tool: ${call.tool}`);
    const record = {tool: call.tool, arguments: call.arguments, result: null, error: null};
    receipt.calls.push(record);
    try {
      const result = await tool.execute(`local-${receipt.calls.length}`, call.arguments);
      // Direct tool checks bypass the model loop. Preserve results in the real
      // session branch so host-owned stateful tools (Todo) can restore their state.
      sessionManager.appendMessage({role: "toolResult", toolCallId: `local-${receipt.calls.length}`,
        toolName: call.tool, content: result.content, details: result.details,
        isError: Boolean(result.isError), timestamp: Date.now()});
      record.result = result;
      const failed = result.isError || result.details?.exitCode;
      if (call.expect_error) {
        if (!failed || !JSON.stringify(result).includes(call.expect_error)) throw new Error("Expected tool rejection was not observed");
      } else if (failed) throw new Error("Tool returned a failed result");
      process.stdout.write(JSON.stringify({tool: call.tool, result}) + "\n");
    } catch (error) {
      record.error = String(error);
      if (call.expect_error && String(error).includes(call.expect_error)) {
        process.stdout.write(JSON.stringify({tool: call.tool, expected_error: record.error}) + "\n");
      } else throw error;
    }
  }
  receipt.status = "passed";
} catch (error) {
  receipt.error = String(error);
  process.exitCode = 1;
  process.stderr.write(String(error) + "\n");
} finally {
  await agentSession?.dispose();
  await loader?.dispose();
  await writeFile(join(outputRoot, "receipt.json"), JSON.stringify(receipt, null, 2) + "\n", {flag: "wx"});
}
