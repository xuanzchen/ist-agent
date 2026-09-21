/** Resolve one annotation task's limits consistently before allocation and execution. */
import {readFileSync} from "node:fs";
import {resolve, join} from "node:path";
import {fileURLToPath} from "node:url";

const defaults = {rounds: 48, attempts: 4, tools: 800, seconds: 4500};

export function annotationBudget({args = [], env = process.env, resume} = {}) {
  const explicit = {};
  for (let i = 0; i < args.length; i++) {
    const flag = args[i];
    if (flag === "--keep-trace") continue;
    if (flag === "--resume") {
      if (!args[i + 1]) throw new Error("--resume needs a task directory");
      resume = args[++i];
    } else if (flag.startsWith("--max-") && Object.hasOwn(defaults, flag.slice(6))) {
      if (!args[i + 1]) throw new Error(`${flag} needs a positive integer`);
      explicit[flag.slice(6)] = args[++i];
    } else {
      throw new Error(`Unknown annotation option: ${flag}`);
    }
  }
  const saved = resume ? JSON.parse(readFileSync(join(resolve(resume), "state.json"), "utf8")) : {};
  const limits = {};
  for (const [key, fallback] of Object.entries(defaults)) {
    const raw = explicit[key] ?? env[`IST_ANNOTATION_MAX_${key.toUpperCase()}`] ?? saved[`max_${key}`] ?? fallback;
    const value = Number(raw);
    if (!/^[1-9][0-9]*$/.test(String(raw)) || !Number.isSafeInteger(value))
      throw new Error(`Annotation max-${key} must be a positive integer`);
    limits[`max_${key}`] = value;
  }
  // The task counts active work; allow host bookkeeping and allocation startup
  // outside that clock. Neither guard may retain the old fixed 75/80-minute cap.
  limits.host_seconds = limits.max_seconds + 600;
  if (limits.host_seconds * 1000 > 2_147_483_647)
    throw new Error("Annotation time budget exceeds the host timer range");
  limits.slurm_minutes = Math.ceil((limits.host_seconds + 300) / 60);
  return limits;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const limits = annotationBudget({args: process.argv.slice(2)});
    for (const key of ["max_rounds", "max_attempts", "max_tools", "max_seconds", "host_seconds", "slurm_minutes"])
      process.stdout.write(String(limits[key]) + "\n");
  } catch (error) {
    process.stderr.write(String(error) + "\n");
    process.exitCode = 1;
  }
}
