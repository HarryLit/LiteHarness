/** Compact token counts; retain the original integer for storage and calculations. */
export function formatTokens(value: number): string {
  const unit = value >= 1024 * 1024 ? "M" : "K";
  const amount = value / (unit === "M" ? 1024 * 1024 : 1024);
  return `${Number(amount.toFixed(unit === "M" || amount < 1 ? 3 : 2))}${unit}`;
}
