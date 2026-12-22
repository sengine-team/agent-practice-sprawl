import { unlink } from "fs";
import { rename } from "./local";

export const R = () => { unlink("gone.txt"); rename("a", "b"); return null; };
