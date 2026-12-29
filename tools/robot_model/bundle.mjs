/* three_entry.js -> web/lib/three.min.js: node bundle.mjs. LICENSES.txt beside it belongs to it. */
import { statSync } from "node:fs";
import { join } from "node:path";
import { build } from "esbuild";

const banner = "/* three.js r188 (MIT, three.js authors) and the meshoptimizer decoder (MIT, Arseny Kapoulkine), "
  + "only the parts the stage uses. See LICENSES.txt. */";
const outfile = join(import.meta.dirname, "../../modules/runtime_console/web/lib/three.min.js");
await build({
  entryPoints: [join(import.meta.dirname, "three_entry.js")], outfile,
  bundle: true, minify: true, format: "esm", legalComments: "none", banner: { js: banner },
});
console.log(`three.min.js: ${Math.round(statSync(outfile).size / 1024)} KB`);
