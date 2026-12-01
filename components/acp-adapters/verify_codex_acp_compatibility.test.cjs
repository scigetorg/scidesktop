#!/usr/bin/env node

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const [guardScript, semverPath] = process.argv.slice(2);
if (!guardScript || !semverPath) {
  console.error("usage: verify_codex_acp_compatibility.test.cjs GUARD_SCRIPT SEMVER_PATH");
  process.exit(2);
}

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "codex-acp-guard-test-"));
try {
  const cases = [
    ["^0.172.0", "0.172.0", "", 0, "satisfies codex-acp ^0.172.0"],
    ["^0.172.0", "0.172.3", "", 0, "satisfies codex-acp ^0.172.0"],
    ["^0.172.0", "0.173.0", "", 1, "outside codex-acp's supported range ^0.172.0"],
    ["^0.172.0", "0.171.0", "", 1, "outside codex-acp's supported range ^0.172.0"],
    ["^0.172.0", "0.172.1-alpha.1", "", 1, "outside codex-acp's supported range ^0.172.0"],
    ["^0.172.1-alpha.0", "0.172.1-alpha.1", "", 0, "satisfies codex-acp ^0.172.1-alpha.0"],
    ["^0.172.0", "0.173.0", "0.173.0", 0, "WARNING: Allowing Codex CLI 0.173.0"],
    ["^0.172.0", "0.173.0", "0.172.9", 1, "does not match 0.173.0"],
    ["^0.172.0", "0.172.0", "0.172.0", 0, "NOTE: CODEX_ACP_RANGE_EXCEPTION=0.172.0 is unnecessary"],
    [null, "0.172.0", "", 1, "does not declare an @openai/codex dependency"],
    [null, "0.172.0", "0.172.0", 1, "does not declare an @openai/codex dependency"],
    ["", "0.172.0", "", 1, "invalid or unbounded @openai/codex range"],
    ["", "0.172.0", "0.172.0", 1, "invalid or unbounded @openai/codex range"],
    ["*", "0.172.0", "", 1, "invalid or unbounded @openai/codex range"],
    ["*", "0.172.0", "0.172.0", 1, "invalid or unbounded @openai/codex range"],
    ["latest", "0.172.0", "", 1, "invalid or unbounded @openai/codex range"],
    ["latest", "0.172.0", "0.172.0", 1, "invalid or unbounded @openai/codex range"],
    ["^0.172.0", "not-a-version", "", 2, "Invalid Codex CLI version"],
  ];

  for (const [supportedRange, codexVersion, rangeException, expectedCode, expectedOutput] of cases) {
    const pkgPath = path.join(tmpDir, "package.json");
    const metadata = { dependencies: {} };
    if (supportedRange !== null) {
      metadata.dependencies["@openai/codex"] = supportedRange;
    }
    fs.writeFileSync(pkgPath, JSON.stringify(metadata));

    const res = spawnSync(
      process.execPath,
      [guardScript, pkgPath, codexVersion, semverPath, rangeException],
      { encoding: "utf8" },
    );
    const combined = `${res.stdout}${res.stderr}`;
    assert.equal(
      res.status,
      expectedCode,
      `case (${JSON.stringify(supportedRange)}, ${codexVersion}, ${rangeException}): ${combined}`,
    );
    assert.ok(combined.includes(expectedOutput), `missing "${expectedOutput}" in: ${combined}`);
  }

  // Relative package.json path (3-arg form)
  const validPkg = path.join(tmpDir, "package.json");
  fs.writeFileSync(validPkg, JSON.stringify({ dependencies: { "@openai/codex": "^0.172.0" } }));
  const relRes = spawnSync(
    process.execPath,
    [path.resolve(guardScript), "package.json", "0.172.0", semverPath],
    { cwd: tmpDir, encoding: "utf8" },
  );
  assert.equal(relRes.status, 0, `${relRes.stdout}${relRes.stderr}`);

  // Null JSON document -> exit 2
  const nullPkg = path.join(tmpDir, "null.json");
  fs.writeFileSync(nullPkg, "null\n");
  const nullRes = spawnSync(
    process.execPath,
    [guardScript, nullPkg, "0.172.0", semverPath],
    { encoding: "utf8" },
  );
  assert.equal(nullRes.status, 2);
  assert.ok(nullRes.stderr.includes("is not a JSON object"), nullRes.stderr);

  // Malformed JSON -> exit 2
  const malformedPkg = path.join(tmpDir, "malformed.json");
  fs.writeFileSync(malformedPkg, "{not-json\n");
  const malformedRes = spawnSync(
    process.execPath,
    [guardScript, malformedPkg, "0.172.0", semverPath],
    { encoding: "utf8" },
  );
  assert.equal(malformedRes.status, 2);
  assert.ok(malformedRes.stderr.includes("Unable to read Codex compatibility metadata"), malformedRes.stderr);

  // Missing file -> exit 2
  const missingRes = spawnSync(
    process.execPath,
    [guardScript, path.join(tmpDir, "missing.json"), "0.172.0", semverPath],
    { encoding: "utf8" },
  );
  assert.equal(missingRes.status, 2);
  assert.ok(missingRes.stderr.includes("Unable to read Codex compatibility metadata"), missingRes.stderr);

  // Invalid semver module -> exit 2
  const badSemver = path.join(tmpDir, "bad-semver.json");
  fs.writeFileSync(badSemver, "{}\n");
  const badSemverRes = spawnSync(
    process.execPath,
    [guardScript, validPkg, "0.172.0", badSemver],
    { encoding: "utf8" },
  );
  assert.equal(badSemverRes.status, 2);
  assert.ok(
    badSemverRes.stderr.includes("does not export valid, validRange, and satisfies"),
    badSemverRes.stderr,
  );

  console.log(`verify_codex_acp_compatibility.test.cjs: ${cases.length + 5} cases passed`);
} finally {
  fs.rmSync(tmpDir, { recursive: true, force: true });
}
