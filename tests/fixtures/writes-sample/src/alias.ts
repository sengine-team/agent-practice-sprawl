import { rm as removePath, rename as mv, readFile as rf } from "fs";

export function aliases(name: string): void {
  removePath("out");
  mv("x", "y");
  rf("z");
  helper("w");
}
