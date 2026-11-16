import { parse } from "lossless-json";
/** Preserve large integers and decimal lexemes before native JSON can round them. */
export function parseFinancialJSON(
  body: string,
): ReturnType<typeof JSON.parse> {
  return parse(body, null, {
    parseNumber(value) {
      if (!/^-?\d+$/.test(value)) return value;
      const exact = BigInt(value);
      return exact > BigInt(Number.MAX_SAFE_INTEGER) ||
        exact < BigInt(Number.MIN_SAFE_INTEGER)
        ? value
        : Number(value);
    },
  });
}
