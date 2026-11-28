import type { Kind, Status, EdgeSource } from "../types";

export type Theme = "light" | "dark";

// Identity colours: one per kind, assigned in this fixed order, never cycled.  Dark theme has its own values
// (lighter, less saturated), not an inversion of the light ones.
export const KIND_ORDER: Kind[] = [
  "qset", "answers", "prefill", "ptail", "screen", "router", "routing", "read", "probe", "report", "note", "unclassified",
];

const KIND_LIGHT: Record<Kind, string> = {
  qset: "#7a7f87", answers: "#4b63d8", prefill: "#0f9488", ptail: "#3b9ccc", screen: "#7d8a24", router: "#a347b8",
  routing: "#c58a0c", read: "#2b2f36", probe: "#c23b6e", report: "#94714f", note: "#9ca3af", unclassified: "#6b7280",
};
const KIND_DARK: Record<Kind, string> = {
  qset: "#a3a9b3", answers: "#8ea0ff", prefill: "#43c7b8", ptail: "#7cc8ee", screen: "#b8c45a", router: "#d38ae3",
  routing: "#f0bd4f", read: "#e8ebf0", probe: "#f07aa4", report: "#c9a682", note: "#7b8290", unclassified: "#8b929e",
};

export const KIND_LABEL: Record<Kind, string> = {
  qset: "题集", answers: "回答", prefill: "预填充", ptail: "prompt 特征", screen: "筛选", router: "router",
  routing: "路由", read: "读数", probe: "探针", report: "报告", note: "日志", unclassified: "未归类",
};

export function kindColor(kind: Kind, theme: Theme): string {
  return (theme === "dark" ? KIND_DARK : KIND_LIGHT)[kind];
}

// Diverging scale for signed values (pp): two hues, neutral grey at zero.  RdBu ends stay distinguishable under
// red-green colour-vision deficiency; ▲ / ▼ icons are the second encoding.
const DIV: Record<Theme, { pos: [number, number, number]; neg: [number, number, number]; mid: [number, number, number] }> = {
  light: { pos: [33, 102, 172], neg: [178, 24, 43], mid: [136, 136, 136] },
  dark: { pos: [103, 169, 236], neg: [244, 109, 104], mid: [150, 150, 150] },
};

export function divergingColor(v: number | null | undefined, theme: Theme, full = 3): string {
  const p = DIV[theme];
  if (v == null || Number.isNaN(v) || Math.abs(v) < 0.05) return `rgb(${p.mid.join(",")})`;
  const t = Math.min(1, 0.35 + (0.65 * Math.abs(v)) / full);
  const end = v > 0 ? p.pos : p.neg;
  const c = end.map((e, i) => Math.round(p.mid[i] + (e - p.mid[i]) * t));
  return `rgb(${c.join(",")})`;
}

export const STATUS_LABEL: Record<Status, string> = {
  ok: "完成", partial: "不完整", failed: "失败", legacy: "旧格式", foreign: "在别的机器", running: "在跑",
};

export const EDGE_DASH: Record<EdgeSource, string | undefined> = {
  structural: undefined,           // solid: read from the files
  convention: "7 5",               // long dash: joined by the naming convention
  journal: "2 4",                  // dotted: inferred from the experiment log
};

export const EDGE_LABEL: Record<EdgeSource, string> = {
  structural: "文件里记录的", convention: "按命名约定", journal: "从实验记录推断",
};
