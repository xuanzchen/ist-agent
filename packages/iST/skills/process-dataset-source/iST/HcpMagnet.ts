import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/** Skill Source magnet of the iST package: the processing workflow without a contract (SKILL.md). */
export class HcpMagnet {
	static readonly module = "skills/process-dataset-source";
	static readonly kind = "skill";
	static readonly source = "iST";
	static build(_context: unknown) {
		return new HcpMagnet();
	}

	readonly kind = "resource:skill";
	readonly source = "iST";

	toResource() {
		return {
			kind: "skill",
			name: "ist-process-dataset",
			source: "iST",
			mergeMode: "replace" as const,
			contentPath: join(dirname(fileURLToPath(import.meta.url)), "SKILL.md"),
		};
	}
}
