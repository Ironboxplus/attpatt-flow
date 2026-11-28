// Overview matrix helpers: one cell = one model x one dataset, never averaged across datasets.
export type Tone = "up" | "down" | "flat" | "none";

export function cellTone(v: number | null | undefined): Tone {
  if (v == null || !Number.isFinite(v)) return "none";
  if (Math.abs(v) < 0.05) return "flat";
  return v > 0 ? "up" : "down";
}

export function formatPp(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return "–";
  if (Math.abs(v) < 0.5 * 10 ** -digits) return (0).toFixed(digits);
  return `${v > 0 ? "+" : "−"}${Math.abs(v).toFixed(digits)}`;
}

export function datasetLabel(d: string): string {
  const known: Record<string, string> = { gpqa: "GPQA", gsm8k: "GSM8K", ifeval: "IFEval", mmlupro: "MMLU-Pro" };
  return known[d] ?? d.toUpperCase();
}
