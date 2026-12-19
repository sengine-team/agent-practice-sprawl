import { z } from "zod";

export const OrderSchema = z
  .object({
    orderId: z.number(),
    "qty": z.number(),
    inner: z.object({ deep: z.string() }),
  })
  .extend({ extra: z.string() });

const plain = { a: 1 };
