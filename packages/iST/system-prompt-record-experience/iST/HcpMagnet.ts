import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/** System-prompt Source magnet of the iST package: how the memory arm records what a run taught, appended to the contract arm's instructions (SYSTEM.md). */
export class HcpMagnet {
	static readonly module = "system-prompt-record-experience";
	static readonly kind = "system-prompt";
	static readonly source = "iST";
	static build(_context: unknown) {
		return new HcpMagnet();
	}

	readonly kind = "resource:system-prompt";
	readonly source = "iST";

	toResource() {
		return {
			kind: "system-prompt",
			name: "record-experience",
			source: "iST",
			mergeMode: "append" as const,
			contentPath: join(dirname(fileURLToPath(import.meta.url)), "SYSTEM.md"),
		};
	}
}
