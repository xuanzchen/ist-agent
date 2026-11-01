/** Installed resources are independent of the user's working directory. */
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

export const installation = resolve(dirname(fileURLToPath(import.meta.url)), "..");
export const packagesRoot = join(installation, "packages");
export const hostRoot = resolve(process.env.MAGENTA_REPO_ROOT ?? join(installation, ".local/references/Magenta"));

/** One Magenta runtime, with explicit role instructions, skills and tool access. */
export async function agentProfile() {
  const role = process.env.IST_AGENT_ROLE ?? "building";
  if (!["building", "optimizing", "processing", "generating"].includes(role)) throw new Error("Unknown iST agent: " + role);
  const root = join(packagesRoot, "iST/agents", role);
  // The processor works through the contract tools; building and optimizing wait for their redesign;
  // generating (the orchestrator's writer, auditor and verifier sessions) gets its tools per session.
  // IST_PROCESSING_PROFILE=processing-source: the benchmark's source-only arm, the same instructions
  // without the contract and its tools; processing-contract: the benchmark's contract arm, as in
  // Bio-Babel the source arm plus only the read-only contract tools (and a note on using them);
  // processing-contract-learn: the memory arm, the contract arm plus recording run experience.
  const processing = process.env.IST_PROCESSING_PROFILE ?? "processing";
  if (!["processing", "processing-source", "processing-contract", "processing-contract-learn"].includes(processing))
    throw new Error("Unknown processing profile: " + processing);
  const basic = ["read", "write", "edit", "bash", "todo"];
  const contract = [...basic, "ist_read_contract", "ist_check_run"];
  const allTools = role !== "processing" || processing === "processing-source" ? basic
    : processing === "processing-contract" ? contract
    : processing === "processing-contract-learn" ? [...contract, "ist_record_experience"]
    : [...contract, "ist_run_progress", "ist_start_run", "ist_run_command", "ist_record_experience"];
  // A host orchestrator can narrow one session's tools, e.g. a read-only reviewer.
  const tools = process.env.IST_AGENT_TOOLS ? process.env.IST_AGENT_TOOLS.split(",").map(t => t.trim()).filter(Boolean) : allTools;
  const orchestration = join(hostRoot, "HarnessComponentProtocol/skills/research-orchestration/pi");
  // IST_BARE_PROFILE=1: no role instructions or skills, e.g. for an orchestrated auditor.
  const bare = process.env.IST_BARE_PROFILE === "1";
  return {
    role, tools, sessionPointer: `session-${role}.json`,
    capabilityPolicy: {capabilities: {toolSearch: false, teammates: false, experiment: false},
      tools: {allow: tools, runtimeMutable: false}},
    resources: {
      // The processor is the iST Harness Package's `processing` profile: its system prompt, skill and
      // tools come from packages/iST, exactly as `magenta --harness-package iST:processing` loads them.
      // The other roles have only their placeholder instructions; a bare session (an orchestrated
      // round) has neither instructions nor skills.
      harnessPackages: role === "processing" && !bare ? [`iST:${processing}`] : [],
      additionalSkillPaths: bare ? [] : [orchestration],
      // Left unset for the processor: an explicit list would replace the Package's system prompt.
      ...(role === "processing" && !bare ? {} : {appendSystemPrompt: bare ? [] : [await readFile(join(root, "AGENT.md"), "utf8")]}),
      // Do not inherit unrelated user/workspace skills into a specialist agent.
      skillsOverride: (base: any) => ({...base, skills: bare ? [] : base.skills.filter((skill: any) =>
        skill.filePath.startsWith(join(packagesRoot, "iST/skills") + "/") || skill.filePath.startsWith(orchestration + "/"))}),
    },
  };
}

/** Production and model-free checks use exactly the same resource assembly. */
export async function loadAgentResources(options: {
  cwd: string; agentDir: string; output: string; descriptorPath: string;
  settingsManager?: any; profile: Awaited<ReturnType<typeof agentProfile>>;
}) {
  const {cwd, agentDir, output, descriptorPath, settingsManager, profile} = options;
  const [{DefaultResourceLoader}, {HcpClientassemble}, {HcpClientloadpackageoverlay},
    {HcpClientpackageinputfromoverlay}, {HcpMagnet}, {HcpServer}] = await Promise.all([
      "pi/coding-agent/src/core/resource-loader.ts",
      "HarnessComponentProtocol/.HCP/assembly/session-hcp.ts",
      "HarnessComponentProtocol/_magenta/packages/package-overlay-v2.ts",
      "HarnessComponentProtocol/_magenta/packages/hcp-client-components.ts",
      "HarnessComponentProtocol/sandbox/magenta/HcpMagnet.ts",
      "HarnessComponentProtocol/sandbox/HcpServer.ts",
    ].map(path => import(pathToFileURL(join(hostRoot, path)).href)));
  const loader = new DefaultResourceLoader({cwd, agentDir, settingsManager,
    harnessPackagesRoot: packagesRoot, ...profile.resources,
    noExtensions: true, noPromptTemplates: true, noThemes: true, noContextFiles: true,
    includeBundledResources: false});
  let diagnostics: any[] = [];
  try {
    await loader.reload({HcpClientprepare: async (hcp: any) => {
      const overlay = await HcpClientloadpackageoverlay({repoRoot: cwd, packagesRoot, selections: ["iST"]});
      const input = await HcpClientpackageinputfromoverlay(overlay);
      const assembled = await HcpClientassemble({hcp, repoRoot: cwd, cwd, cacheRoot: join(output, "cache"),
        includeGenerated: false, components: [
          {module: "sandbox", kind: "sandbox", name: "sandbox", product: "capability", source: "magenta",
            selected: true, autoload: true, requires: [], descriptorPath, HcpMagnet, HcpServer},
          ...input.components,
        ]});
      diagnostics = [...input.diagnostics, ...input.toolDiagnostics, ...assembled.diagnostics];
      if (diagnostics.some((d: any) => d.type === "error")) throw new Error("Site HCP assembly failed");
    }});
    return {loader, diagnostics};
  } catch (error) {
    await loader.dispose();
    throw error;
  }
}

export async function sandboxDescriptor(output: string) {
  const source = join(installation, "config/hcp");
  if (!process.env.IST_WORKSPACE) return join(source, "sandbox.toml");
  const workspace = resolve(process.env.IST_WORKSPACE);
  if (workspace !== process.cwd()) throw new Error("Workspace must match the session working directory");
  const siteFile = resolve(process.env.IST_AGENT_SITE_FILE!);
  const site = JSON.parse(await readFile(siteFile, "utf8"));
  const directory = join(output, "sandbox");
  await mkdir(directory);
  for (const name of ["readonly-fs", "workspace-write"]) {
    const providers: any[] = [site, ...Object.values(site.routes ?? {}), ...Object.values(site.methods ?? {})];
    const reads = [...new Set([workspace, installation, siteFile, ...providers.flatMap(p =>
      [p.dataset_root, p.pipeline_root, p.numerical_python ? dirname(p.numerical_python) : undefined].filter(Boolean))])];
    // Atomic specification writes and result-pointer replacement use temporary siblings.
    const writes = name === "readonly-fs" ? [] : [workspace];
    const text = (await readFile(join(source, name + ".toml"), "utf8"))
      .replace(/^fs_read = .*$/m, "fs_read = " + JSON.stringify(reads))
      .replace(/^fs_write = .*$/m, "fs_write = " + JSON.stringify(writes));
    await writeFile(join(directory, name + ".toml"), text, {flag: "wx"});
  }
  await writeFile(join(directory, "sandbox.toml"), await readFile(join(source, "sandbox.toml")), {flag: "wx"});
  return join(directory, "sandbox.toml");
}
