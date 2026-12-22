import { unlink as drop } from "node:fs";

export const A = () => { drop("gone.txt"); return null; };
