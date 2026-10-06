import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

type Product = { kind: string; toTool(): unknown; close?(): void | Promise<void> };
type Context = { settings?: { HcpClientbuildtools?: (descriptor: unknown, context: Context) => Promise<Product[]> } };

export class HcpMagnet {
  static readonly module = "tools/ist-processor-run";
  static readonly kind = "tool";
  static readonly source = "iST";
  static async build(context: Context) {
    const build = context.settings?.HcpClientbuildtools;
    if (typeof build !== "function") throw new Error("iST requires the host package tool builder");
    const products = await build({ kind: "tool", name: "ist-processor-run", source: "iST",
      descriptorPath: join(dirname(fileURLToPath(import.meta.url)), "ist-processor-run.toml") }, context);
    return products.map(product => new HcpMagnet(product));
  }
  readonly kind: string;
  readonly source = "iST";
  constructor(private readonly product: Product) { this.kind = product.kind; }
  toTool() { return this.product.toTool(); }
  async dispose() { await this.product.close?.(); }
}
