import { rename, unlink as rm } from "node:fs/promises";
import { writeFile } from "./local";

export async function regressions(): Promise<void> {
  await rename("a", "b");
  await rm("gone.txt");
  await writeFile("local.txt", "x");
}
