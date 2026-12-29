// Use CLI 0.4.7's own adapters for preparation, native engine and LCIA extraction.
// All datasets are inline. Offline execution never needs a session or network.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const [adapters, stage, count] = process.argv.slice(2);
const load = file => import(pathToFileURL(join(adapters, file)).href);
const { prepareModelInput, calculateLocalModel } = await load("model-calculation.js");
const { readLocalCalculation } = await load("calculation.js");
const offline = () => { throw new Error("Remote lookup disabled"); };

for (let start = 0; start < Number(count); start += 128) {
    const items = [];
    for (let i = start; i < Math.min(Number(count), start + 128); i++) {
        const file = join(stage, i + ".json");
        const request = JSON.parse(readFileSync(file, "utf8"));
        const prepared = await prepareModelInput(request, file, process.env, offline);
        const bytes = Buffer.from(JSON.stringify(prepared) + "\n");
        writeFileSync(file, bytes);
        items.push({id: String(i), file, outputDir: join(stage, String(i)), maxInputBytes: bytes.length});
    }
    const batch = {schemaVersion: "lca.model-batch-input.v1", items};
    const report = calculateLocalModel({batch, jobs: 4, threads: 1, timeoutMs: 120000}, process.env);
    if (report.status !== "completed") {
        throw new Error(JSON.stringify(report.items.filter(item => item.status !== "completed").slice(0, 10)));
    }
    for (const {outputDir} of items) {
        const result = JSON.parse(readFileSync(join(outputDir, "result.json"), "utf8"));
        if (!result.completeLciaScores) throw new Error("Incomplete LCIA scores in " + outputDir);
        const lcia = readLocalCalculation(outputDir, "lcia");
        writeFileSync(join(outputDir, "calc_lcia.json"), JSON.stringify(lcia, null, 2) + "\n");
    }
}
