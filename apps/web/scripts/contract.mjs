import { readFileSync, writeFileSync } from "node:fs";
import { parseArgs } from "node:util";
import openapiTS, { astToString } from "openapi-typescript";

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

async function main() {
  const { positionals, values } = parseArgs({
    allowPositionals: true,
    options: { write: { type: "boolean" }, target: { type: "string" } },
  });
  if (positionals.length !== 1) {
    throw new Error("Usage: contract.mjs [--write] [--target <contract.ts>] <schema.json>");
  }

  const source = readFileSync(positionals[0], "utf8");
  let schema;
  try {
    schema = JSON.parse(source);
  } catch {
    throw new Error("Schema file must contain valid JSON.");
  }
  if (
    !isRecord(schema) ||
    typeof schema.openapi !== "string" ||
    !/^3\.[01]\.\d+$/.test(schema.openapi) ||
    !isRecord(schema.info) ||
    typeof schema.info.title !== "string" ||
    typeof schema.info.version !== "string" ||
    !isRecord(schema.paths) ||
    Object.keys(schema.paths).length === 0
  ) {
    throw new Error("Expected an OpenAPI 3.0 or 3.1 document with info and nonempty paths.");
  }

  const contract = astToString(await openapiTS(schema));
  const target = values.target ?? new URL("../src/lib/api.generated.ts", import.meta.url);

  if (values.write) {
    writeFileSync(target, contract, "utf8");
  } else {
    const normalize = (text) => text.replaceAll("\r\n", "\n");
    if (normalize(readFileSync(target, "utf8")) !== normalize(contract)) {
      throw new Error("API contract drift. Generate types from the current FastAPI OpenAPI schema.");
    }
    console.log("Generated OpenAPI contract matches FastAPI.");
  }
}

try {
  await main();
} catch (error) {
  console.error(`OpenAPI contract: ${error.message}`);
  process.exitCode = 1;
}
