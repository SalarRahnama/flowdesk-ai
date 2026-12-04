import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../../../", import.meta.url));
const checker = join(root, "apps/web/scripts/contract.mjs");
const generated = join(root, "apps/web/src/lib/api.generated.ts");
const verifier = join(root, "scripts/verify_contract.py");
const python = join(
  root,
  process.platform === "win32" ? "apps/api/.venv/Scripts/python.exe" : "apps/api/.venv/bin/python",
);
function fixture(type = "string") {
  return {
    openapi: "3.1.0",
    info: { title: "Synthetic fixture", version: "1.0.0" },
    paths: {
      "/fixture": {
        get: {
          operationId: "readFixture",
          responses: {
            200: {
              description: "Synthetic response",
              content: { "application/json": { schema: { type } } },
            },
          },
        },
      },
    },
  };
}

function workspace(t) {
  const directory = mkdtempSync(join(tmpdir(), "flowdesk contract test "));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  return directory;
}

function check(...args) {
  const result = spawnSync(process.execPath, [checker, ...args], { encoding: "utf8", timeout: 20_000 });
  assert.ifError(result.error);
  return result;
}

function verify(directory, producer) {
  const scratch = join(directory, "schema temp");
  mkdirSync(scratch);
  const env = { ...process.env, TMPDIR: scratch, TMP: scratch, TEMP: scratch };
  if (producer !== undefined) {
    const packages = join(directory, "fixture packages");
    const module = join(packages, "flowdesk");
    mkdirSync(module, { recursive: true });
    writeFileSync(join(module, "__init__.py"), "");
    writeFileSync(join(module, "openapi.py"), producer);
    env.PYTHONPATH = packages;
  }
  const result = spawnSync(python, [verifier], { cwd: root, env, encoding: "utf8", timeout: 30_000 });
  assert.ifError(result.error);
  assert.deepEqual(readdirSync(scratch), [], "temporary schema directory should be removed");
  return result;
}

function fixtureFile(directory) {
  const file = join(directory, "fixture schema.json");
  writeFileSync(file, JSON.stringify(fixture()), "utf8");
  return file;
}

test("current FastAPI schema matches the tracked contract and cleans up", (t) => {
  const before = readFileSync(generated);
  const result = verify(workspace(t));
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /Exported current FastAPI OpenAPI schema/);
  assert.match(result.stdout, /Generated OpenAPI contract matches FastAPI/);
  assert.deepEqual(readFileSync(generated), before);
});

test("write mode generates expected types from schema and target paths with spaces", (t) => {
  const directory = workspace(t);
  const target = join(directory, "generated fixture.ts");
  const result = check("--write", "--target", target, fixtureFile(directory));
  assert.equal(result.status, 0, result.stderr);
  const output = readFileSync(target, "utf8");
  assert.match(output, /"\/fixture": \{/);
  assert.match(output, /"application\/json": string;/);
});

test("check mode accepts CRLF and leaves the target untouched", (t) => {
  const directory = workspace(t);
  const target = join(directory, "generated fixture.ts");
  const schema = fixtureFile(directory);
  const written = check("--write", "--target", target, schema);
  assert.equal(written.status, 0, written.stderr);
  const before = readFileSync(target, "utf8").replace(/\r?\n/g, "\r\n");
  writeFileSync(target, before, "utf8");
  const result = check("--target", target, schema);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(readFileSync(target, "utf8"), before);
});

test("genuine schema drift fails without changing the isolated contract", (t) => {
  const directory = workspace(t);
  const target = join(directory, "generated fixture.ts");
  const schema = fixtureFile(directory);
  const written = check("--write", "--target", target, schema);
  assert.equal(written.status, 0, written.stderr);
  const before = readFileSync(target);
  writeFileSync(schema, JSON.stringify(fixture("integer")), "utf8");
  const result = check("--target", target, schema);
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stderr, /API contract drift/);
  assert.deepEqual(readFileSync(target), before);
});

test("missing schema file fails", (t) => {
  const result = check(join(workspace(t), "missing schema.json"));
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stderr, /ENOENT/);
});

for (const [name, content, error] of [
  ["malformed JSON", '{"openapi":', /must contain valid JSON/],
  ["empty schema file", "", /must contain valid JSON/],
  ["invalid OpenAPI document", '{"openapi":"3.1.0","info":{},"paths":[]}', /Expected an OpenAPI/],
]) {
  test(`${name} fails`, (t) => {
    const file = join(workspace(t), "invalid schema.json");
    writeFileSync(file, content, "utf8");
    const result = check(file);
    assert.equal(result.status, 1, result.stderr);
    assert.match(result.stderr, error);
  });
}

const printFixture = `print(${JSON.stringify(JSON.stringify(fixture()))})\n`;

test("failed producer skips comparison, propagates exit 23, and cleans up", (t) => {
  const result = verify(workspace(t), printFixture + "raise SystemExit(23)\n");
  assert.equal(result.status, 23, result.stderr);
  assert.match(result.stderr, /FastAPI schema export failed \(exit 23\)/);
  assert.doesNotMatch(result.stdout + result.stderr, /Exported current|API contract drift|contract matches/);
});

test("checker failure propagates exit 1 and cleans up", (t) => {
  const result = verify(workspace(t), printFixture);
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stdout, /Exported current FastAPI OpenAPI schema/);
  assert.match(result.stderr, /API contract drift/);
});
