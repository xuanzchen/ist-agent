import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
export class HcpMagnet {
  static readonly module = "skills/ist-analysis";
  static readonly kind = "skill";
  static readonly source = "iST";
  static build() { return new HcpMagnet(); }
  readonly kind = "resource:skill";
  readonly source = "iST";
  toResource() {
    return { kind: "skill", name: "ist-analysis", source: "iST", mergeMode: "replace" as const,
      contentPath: join(dirname(fileURLToPath(import.meta.url)), "SKILL.md") };
  }
}
