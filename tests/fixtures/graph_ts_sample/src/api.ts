import { price } from "./core";

export function handle(raw: string): string {
  return String(price(raw));
}
