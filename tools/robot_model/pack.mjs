/* The raw files of step_to_glb.py -> the small ones of the console: node pack.mjs <folder of the raw files> */
import { copyFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { NodeIO } from "@gltf-transform/core";
import { ALL_EXTENSIONS } from "@gltf-transform/extensions";
import { dedup, meshopt, prune, simplify, weld } from "@gltf-transform/functions";
import { MeshoptDecoder, MeshoptEncoder, MeshoptSimplifier } from "meshoptimizer";

const raw = process.argv[2];
if (!raw) throw new Error("node pack.mjs <folder of the raw files>");
const model = join(import.meta.dirname, "../../modules/runtime_console/web/model");

// ratio: share of the triangles to aim for; error: largest change of shape, as a share of the size
const FILES = {
  "robot_raw.glb": { to: "robot.glb", ratio: 0.3, error: 0.0004 },
  "inside_raw.glb": { to: "inside.glb", ratio: 0.15, error: 0.006 }, // seen through the shell, so it may be coarser
};

await Promise.all([MeshoptEncoder.ready, MeshoptSimplifier.ready]);
const io = new NodeIO()
  .registerExtensions(ALL_EXTENSIONS)
  .registerDependencies({ "meshopt.encoder": MeshoptEncoder, "meshopt.decoder": MeshoptDecoder });

for (const [from, { to, ratio, error }] of Object.entries(FILES)) {
  const file = await io.read(join(raw, from));
  await file.transform(
    dedup(),
    weld(),
    simplify({ simplifier: MeshoptSimplifier, ratio, error }),
    prune(),
    meshopt({ encoder: MeshoptEncoder, level: "high", quantizePosition: 14, quantizeNormal: 8 }),
  );
  await io.write(join(model, to), file);
  const shapes = file.getRoot().listMeshes().flatMap((mesh) => mesh.listPrimitives());
  const triangles = shapes.reduce((sum, shape) => sum + shape.getIndices().getCount() / 3, 0);
  console.log(`${to}: ${Math.round(statSync(join(model, to)).size / 1024)} KB, ${triangles} triangles`);
}
copyFileSync(join(raw, "rig.json"), join(model, "rig.json"));
