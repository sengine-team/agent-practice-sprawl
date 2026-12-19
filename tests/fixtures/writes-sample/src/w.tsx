import * as fs from "node:fs";

export function View(): JSX.Element {
  const onClick = (): void => {
    fs.writeFileSync("x.txt", "1");
    process.env.SPRAWL_TSX = "1";
  };
  return <button onClick={onClick}>save</button>;
}
