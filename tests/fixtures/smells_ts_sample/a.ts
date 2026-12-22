export function swallow(): void {
  try {
    risky();
  } catch (e) {}
}

// const leftover = compute(1);

export function many(a: number, b: number, c: number, d: number, e: number, f: number): number {
  return a + b + c + d + e + f;
}

export function tangled(n: number): number {
  if (n > 0) {
    if (n > 1) {
      if (n > 2) {
        if (n > 3) {
          if (n > 4) {
            if (n > 5) {
              return n;
            }
          }
        }
      }
    }
  }
  return 0;
}
