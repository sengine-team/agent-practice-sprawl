import * as fs from "node:fs";
import { createHash } from "node:crypto";

export function writeAtomic(path: string, text: string): void {
  fs.writeFileSync(`${path}.tmp`, text);
  fs.renameSync(`${path}.tmp`, path);
}

export function readConfig(path: string): unknown {
  return JSON.parse(fs.readFileSync(path, "utf8"));
}

export function digest(path: string): string {
  return createHash("sha256").update(fs.readFileSync(path)).digest("hex");
}

export function swap(text: string): string {
  return text.replace("a", "b");
}
