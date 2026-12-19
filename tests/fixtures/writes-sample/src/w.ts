import * as fs from "node:fs";
import * as state from "./state";
import { writeFileSync } from "node:fs";

const OUT = "out/report.txt";

export async function writes(db: Db, name: string): Promise<void> {
  fs.writeFileSync("log.txt", "x");
  await fs.promises.mkdir(name, { recursive: true });
  writeFileSync(OUT, "x");
  fs.readFileSync("read.txt");
  fs.renameSync("a", "b");
  process.env.SPRAWL_HOME = "/x";
  process.env["SPRAWL_X"] = "1";
  delete process.env.SPRAWL_Y;
  db.run("INSERT INTO findings VALUES (?)", 1);
  db.query(`delete from runs where id = ${name}`);
  db.query("select 1");
  state.counter = 2;
  name.length = 3;
}
