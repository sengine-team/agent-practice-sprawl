/** @internal */
export function hidden(): number {
  return 1;
}

export function shown(): number {
  return hidden();
}
