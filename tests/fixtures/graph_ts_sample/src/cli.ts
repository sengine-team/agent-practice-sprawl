import { readFileSync } from "node:fs";
import { z } from "zod";
import { handle } from "./api";
import { price } from "./core";

console.log(handle(readFileSync(0, "utf8")), price("1"), z);
