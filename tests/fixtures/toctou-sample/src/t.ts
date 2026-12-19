import * as fs from "fs";
import { existsSync, mkdirSync } from "fs";

export function create(p: string): void {
  if (!fs.existsSync(p)) {
    fs.writeFileSync(p, "x");
  }
}

export function createFixed(p: string): void {
  fs.writeFileSync(p, "x", { flag: "wx" });
}

export function makeDir(out: string): void {
  if (!existsSync(out)) {
    fs.mkdirSync(out);
  }
}

export function makeDirFixed(out: string): void {
  fs.mkdirSync(out, { recursive: true });
}

export function remove(p: string): void {
  if (fs.existsSync(p)) {
    fs.unlinkSync(p);
  }
}

export function access(p: string): void {
  try {
    fs.accessSync(p, fs.constants.W_OK);
    fs.appendFileSync(p, "x");
  } catch {
    return;
  }
}

export function replace(p: string): void {
  if (fs.existsSync(p)) {
    fs.writeFileSync(p, "new");
  }
}

export function createAfterReturn(p: string): void {
  if (fs.existsSync(p)) return;
  fs.writeFileSync(p, "x");
}

export function messageOnly(p: string): void {
  if (!fs.existsSync(p)) {
    console.log("missing", p);
  }
}

export function freshTemp(): void {
  const work = fs.mkdtempSync("/tmp/x");
  if (!fs.existsSync(work)) {
    fs.mkdirSync(work);
  }
}
