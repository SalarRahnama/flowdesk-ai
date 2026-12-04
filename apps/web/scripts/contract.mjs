import { readFileSync, writeFileSync } from "node:fs";
import openapiTS, { astToString } from "openapi-typescript";

const schema = JSON.parse(readFileSync(0, "utf8"));
const contract = astToString(await openapiTS(schema));
const target = new URL("../src/lib/api.generated.ts", import.meta.url);

if (process.argv.includes("--write")) {
  writeFileSync(target, contract, "utf8");
} else if (readFileSync(target, "utf8").replaceAll("\r\n", "\n") !== contract) {
  console.error("API contract drift. Generate types from the current FastAPI OpenAPI schema.");
  process.exitCode = 1;
} else {
  console.log("Generated OpenAPI contract matches FastAPI.");
}
