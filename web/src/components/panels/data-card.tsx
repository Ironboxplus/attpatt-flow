"use client";

// The "实际数据" part of a card, after the Hugging Face dataset viewer: one column per field with a small histogram or
// frequency bars over its header and the column statistics, then the first rows.  Charts are plain SVG (one hue, thin
// bars, a native tooltip per bar): about a dozen tiny charts per card, no chart library needed for that.
import type { ColumnInfo, DataCard } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Clamp } from "./clamp";

const TYPE_LABEL: Record<string, string> = {
  int: "整数", float: "小数", bool: "布尔", string_label: "类别", string_text: "文本（长度）", list: "列表（长度）",
  class_label: "类别", datetime: "时间",
};

function fmt(v: unknown): string {
  if (v == null) return "–";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : Math.abs(v) >= 100 ? v.toFixed(1) : v.toPrecision(3);
  return String(v);
}

export function MiniHist({ c, w = 132, h = 30 }: { c: ColumnInfo; w?: number; h?: number }) {
  const s = c.column_statistics;
  if (s.histogram && s.histogram.hist.length) {
    const { hist, bin_edges: e } = s.histogram;
    const max = Math.max(1, ...hist);
    const bw = w / hist.length;
    return (
      <svg width={w} height={h} role="img" aria-label={`${c.column_name} 分布`} className="block">
        <line x1={0} y1={h - 0.5} x2={w} y2={h - 0.5} stroke="var(--border)" strokeWidth={1} />
        {hist.map((n, i) => {
          const bh = n ? Math.max(1.5, (n / max) * (h - 3)) : 0;
          return (
            <rect key={i} x={i * bw + 0.5} y={h - 1 - bh} width={Math.max(1, bw - 1.5)} height={bh} rx={1}
                  fill="var(--primary)" fillOpacity={0.55}>
              <title>{`${fmt(e[i])} – ${fmt(e[i + 1])}：${n} 行`}</title>
            </rect>
          );
        })}
      </svg>
    );
  }
  if (s.frequencies) {
    const entries = Object.entries(s.frequencies).sort((a, b) => b[1] - a[1]).slice(0, 4);
    const total = Object.values(s.frequencies).reduce((a, b) => a + b, 0) || 1;
    return (
      <div className="flex flex-col gap-0.5" style={{ width: w }}>
        {entries.map(([k, n]) => (
          <div key={k} className="flex items-center gap-1 text-[10px] leading-none" title={`${k}：${n} 行（${Math.round((n / total) * 100)}%）`}>
            <span className="h-[6px] rounded-[1px]" style={{ width: Math.max(2, (n / total) * (w - 54)), background: "var(--primary)", opacity: 0.55 }} />
            <span className="truncate font-mono text-muted-foreground">{k}</span>
          </div>
        ))}
      </div>
    );
  }
  return <div style={{ width: w, height: h }} />;
}

function Stats({ c }: { c: ColumnInfo }) {
  const s = c.column_statistics;
  const nan = s.nan_count ? ` · 空 ${s.nan_count}` : "";
  if (s.frequencies && c.column_type !== "bool") return <span>{s.n_unique ?? Object.keys(s.frequencies).length} 类{nan}</span>;
  if (c.column_type === "bool" && s.frequencies) return <span>真 {s.frequencies.True ?? 0} · 假 {s.frequencies.False ?? 0}{nan}</span>;
  return <span>{fmt(s.min)} – {fmt(s.max)} · 均值 {fmt(s.mean)} · 中位 {fmt(s.median)}{nan}</span>;
}

function cell(v: unknown): string {
  if (v == null) return "";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export function DataCardView({ card }: { card: DataCard }) {
  const st = card.statistics;
  const cols = st?.statistics ?? [];
  const names = card.sample.length ? Object.keys(card.sample[0]) : cols.map((c) => c.column_name);
  return (
    <div className="space-y-3" data-testid="data-card">
      <ul className="space-y-0.5 text-[11px]">
        {card.files.slice(0, 6).map((f) => (
          <li key={f.path} className="flex gap-2">
            <span className="min-w-0 flex-1 truncate font-mono" title={f.path}>{f.path}</span>
            <span className="shrink-0 font-mono text-muted-foreground">{f.rows != null ? `${f.rows} 行 · ` : ""}{(f.bytes / 1024).toFixed(0)} KB</span>
          </li>
        ))}
        {card.files_total > 6 && <li className="text-muted-foreground">还有 {card.files_total - 6} 个文件</li>}
      </ul>
      {st && (
        <p className="text-[11px] text-muted-foreground">
          {st.num_examples} 行{st.partial ? "（统计只读了前面一部分行）" : ""} · {cols.length} 列
          {st.skipped_columns && st.skipped_columns.length > 0 ? ` · 未统计 ${st.skipped_columns.length} 列（嵌套或空）` : ""}
        </p>
      )}
      {cols.length > 0 && (
        <div className="scrollbar-thin overflow-x-auto rounded-md border">
          <table className="text-[11px]" data-testid="column-table">
            <thead>
              <tr className="align-top">
                {cols.map((c) => (
                  <th key={c.column_name} className="border-r px-2 pb-1.5 pt-1.5 text-left font-normal last:border-r-0">
                    <div className="font-mono font-medium text-foreground">{c.column_name}</div>
                    <div className="mb-1 text-[10px] text-muted-foreground">{TYPE_LABEL[c.column_type] ?? c.column_type}</div>
                    <MiniHist c={c} />
                    <div className="mt-1 whitespace-nowrap text-[10px] text-muted-foreground"><Stats c={c} /></div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {card.sample.map((r, i) => (
                <tr key={i} className="border-t align-top">
                  {cols.map((c) => (
                    <td key={c.column_name} className={cn("max-w-[220px] border-r px-2 py-1 font-mono last:border-r-0")}>
                      <Clamp className="break-all">{cell(r[c.column_name])}</Clamp>
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!cols.length && card.sample.length > 0 && (
        <pre className="scrollbar-thin max-h-56 overflow-auto rounded bg-muted px-2 py-1 font-mono text-[10.5px]">
          {JSON.stringify(card.sample.slice(0, 3), null, 1)}
        </pre>
      )}
      {!st && !card.sample.length && names.length === 0 && <p className="text-[11.5px] text-muted-foreground">这个节点没有可统计的数据文件</p>}
    </div>
  );
}
