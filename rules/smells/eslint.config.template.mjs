// ESLint flat config for agent-practice-sprawl's TypeScript and JavaScript smells.
// agent-practice-sprawl replaces __RULES__ with a JSON object of the rules to run, with
// each threshold taken from the smell catalogue after the repo's overrides, and
// __PINS__ with a JSON object of the exact package versions it installs.
// The typescript-eslint parser runs without `project`, so no rule here needs
// type information and the repo needs no node_modules.
import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { delimiter, dirname, join } from "node:path";
import { pathToFileURL } from "node:url";

const RULES = __RULES__;
const PINS = __PINS__;
const PACKAGES = Object.keys(PINS);

const pinned = (dir) =>
  PACKAGES.every((name) => {
    const manifest = join(dir, name, "package.json");
    return existsSync(manifest) && JSON.parse(readFileSync(manifest, "utf8")).version === PINS[name];
  });

// `npx -p` installs the plugins in its own cache and puts that cache's .bin on
// PATH. An ES module config cannot see them through NODE_PATH, so find the
// cache's node_modules from PATH and import from there. Only a node_modules
// that holds every pinned package at its pinned version counts, so a repo's own
// install is never used.
const modules = (process.env.PATH ?? "")
  .split(delimiter)
  .filter((entry) => entry.endsWith(join("node_modules", ".bin")))
  .map((entry) => dirname(entry))
  .find(pinned);
if (modules === undefined) {
  // Exit without a stack trace so the message is the last line on stderr.
  console.error(
    `agent-practice-sprawl: the npx install of the ESLint plugins with the pinned versions is not on PATH (${PACKAGES.map((name) => `${name}@${PINS[name]}`).join(", ")})`,
  );
  process.exit(2);
}
const load = async (name) => {
  const file = createRequire(join(modules, "resolve.js")).resolve(name);
  return (await import(pathToFileURL(file).href)).default;
};
const sonarjs = await load("eslint-plugin-sonarjs");
const tseslint = await load("typescript-eslint");

export default [
  {
    // basePath relies on the caller running ESLint with cwd at the repo root.
    basePath: process.cwd(),
    files: ["**/*.{js,jsx,mjs,cjs,ts,tsx,mts,cts}"],
    languageOptions: { parser: tseslint.parser },
    plugins: { sonarjs },
    rules: RULES,
  },
];
