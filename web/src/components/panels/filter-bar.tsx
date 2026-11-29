"use client";

import { FileText, SlidersHorizontal, X } from "lucide-react";
import type { Kind } from "@/lib/types";
import type { Filter } from "@/lib/graph/filter";
import { KIND_LABEL, KIND_ORDER, kindColor, type Theme } from "@/lib/graph/palette";
import { datasetLabel } from "@/lib/graph/cells";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Button } from "@/components/ui/button";
import { Toggle } from "@/components/ui/toggle";
import { KIND_ICON } from "@/components/flow/icons";
import { cn } from "@/lib/utils";

const ITEM = "h-7 px-2 text-[11.5px] font-normal data-[state=on]:bg-accent data-[state=on]:font-medium data-[state=on]:text-accent-foreground";
// phone (the filter sheet): tap targets of at least 44 px, groups wrap instead of scrolling sideways
const BIG = "h-11 min-w-11 px-3 text-[13px] font-normal data-[state=on]:bg-accent data-[state=on]:font-medium data-[state=on]:text-accent-foreground";

function Seg({ label, values, value, onChange, format, testid, big }: {
  label: string; values: string[]; value: string[]; onChange: (v: string[]) => void; format?: (v: string) => string; testid?: string;
  big?: boolean;
}) {
  if (values.length < 2) return null;
  return (
    <div className={big ? "flex flex-col gap-1.5" : "flex shrink-0 items-center gap-1.5"} data-testid={testid}>
      <span className={big ? "text-[12px] text-muted-foreground" : "text-[11px] text-muted-foreground"}>{label}</span>
      <ToggleGroup type="multiple" variant="outline" size="sm" spacing={big ? 1 : 0} value={value} onValueChange={onChange} aria-label={label}
                   className={big ? "flex-wrap justify-start" : undefined}>
        {values.map((v) => (
          <ToggleGroupItem key={v} value={v} className={cn(big ? BIG : ITEM, "font-mono")} aria-label={v}>{format ? format(v) : v}</ToggleGroupItem>
        ))}
      </ToggleGroup>
    </div>
  );
}

/** the kind toggles: a vertical list in the desktop popover, wrapping buttons in the phone's sheet */
function KindToggles({ filter, setFilter, theme, item, wrap }: {
  filter: Filter; setFilter: (f: Filter) => void; theme: Theme; item: string; wrap?: boolean;
}) {
  return (
    <ToggleGroup type="multiple" orientation={wrap ? "horizontal" : "vertical"} variant={wrap ? "outline" : "default"} spacing={wrap ? 1 : 0}
                 value={filter.kinds} onValueChange={(v) => setFilter({ ...filter, kinds: v as Kind[] })}
                 className={wrap ? "flex-wrap justify-start" : "w-full"}>
      {KIND_ORDER.filter((k) => k !== "report" && k !== "note").map((k) => {
        const Icon = KIND_ICON[k];
        return (
          <ToggleGroupItem key={k} value={k} className={cn(item, "justify-start gap-2", !wrap && "rounded-md!")}>
            <Icon className="size-3.5" style={{ color: kindColor(k, theme) }} />{KIND_LABEL[k]}
          </ToggleGroupItem>
        );
      })}
    </ToggleGroup>
  );
}

export interface FilterOptions {
  models: string[];
  datasets: string[];
  splits: string[];
  machines: string[];
}

export function FilterBar({ filter, setFilter, scope, setScope, showReports, setShowReports, options, theme, shown, members, total, layout = "bar" }: {
  filter: Filter; setFilter: (f: Filter) => void; scope: "cells" | "all"; setScope: (s: "cells" | "all") => void;
  showReports: boolean; setShowReports: (v: boolean) => void;
  options: FilterOptions; theme: Theme; shown: number; members: number; total: number;
  /** bar = the desktop toolbar; sheet = the same controls stacked for the phone's filter sheet */
  layout?: "bar" | "sheet";
}) {
  const active = filter.models.length + filter.datasets.length + filter.splits.length + filter.kinds.length + filter.machines.length > 0;
  const clear = () => setFilter({ ...filter, models: [], datasets: [], splits: [], kinds: [], machines: [] });
  if (layout === "sheet") {
    return (
      <div className="flex flex-col gap-4 px-4 pb-6" role="group" aria-label="筛选" data-testid="filter-panel">
        <div className="flex items-center gap-2">
          <span className="font-mono text-[12px] text-muted-foreground" data-testid="shown">{shown} 张卡片 · {members} 个数据节点 · 共 {total} 个实验</span>
          {active && <Button variant="outline" className="ml-auto h-11 text-[13px]" onClick={clear}><X />清除筛选</Button>}
        </div>
        <ToggleGroup type="single" variant="outline" spacing={1} value={scope} className="flex-wrap justify-start"
                     onValueChange={(v) => v && setScope(v as "cells" | "all")} aria-label="范围" data-testid="scope">
          <ToggleGroupItem value="cells" className={BIG}>只看单元内实验</ToggleGroupItem>
          <ToggleGroupItem value="all" className={BIG}>全部实验</ToggleGroupItem>
        </ToggleGroup>
        <Toggle variant="outline" pressed={showReports} onPressedChange={setShowReports} className={cn(BIG, "self-start")} data-testid="show-reports"
                aria-label="显示报告">
          <FileText />显示报告
        </Toggle>
        <Seg big label="模型" values={options.models} value={filter.models} onChange={(v) => setFilter({ ...filter, models: v })} testid="f-model" />
        <Seg big label="数据集" values={options.datasets} value={filter.datasets} format={datasetLabel}
             onChange={(v) => setFilter({ ...filter, datasets: v })} testid="f-dataset" />
        <Seg big label="划分" values={options.splits} value={filter.splits} onChange={(v) => setFilter({ ...filter, splits: v })} />
        <Seg big label="机器" values={options.machines} value={filter.machines} onChange={(v) => setFilter({ ...filter, machines: v })} />
        <div className="flex flex-col gap-1.5" data-testid="f-kind">
          <span className="text-[12px] text-muted-foreground">种类</span>
          <KindToggles filter={filter} setFilter={setFilter} theme={theme} item={BIG} wrap />
        </div>
      </div>
    );
  }
  return (
    <div className="scrollbar-thin flex h-11 items-center gap-4 overflow-x-auto border-b px-4" role="toolbar" aria-label="筛选">
      <ToggleGroup type="single" variant="outline" size="sm" spacing={0} value={scope}
                   onValueChange={(v) => v && setScope(v as "cells" | "all")} aria-label="范围" data-testid="scope">
        <ToggleGroupItem value="cells" className={ITEM}>只看单元内实验</ToggleGroupItem>
        <ToggleGroupItem value="all" className={ITEM}>全部实验</ToggleGroupItem>
      </ToggleGroup>
      <Toggle variant="outline" size="sm" pressed={showReports} onPressedChange={setShowReports} className={ITEM} data-testid="show-reports"
              aria-label="显示报告">
        <FileText />显示报告
      </Toggle>
      <Seg label="模型" values={options.models} value={filter.models} onChange={(v) => setFilter({ ...filter, models: v })} testid="f-model" />
      <Seg label="数据集" values={options.datasets} value={filter.datasets} format={datasetLabel}
           onChange={(v) => setFilter({ ...filter, datasets: v })} testid="f-dataset" />
      <Seg label="划分" values={options.splits} value={filter.splits} onChange={(v) => setFilter({ ...filter, splits: v })} />
      <Seg label="机器" values={options.machines} value={filter.machines} onChange={(v) => setFilter({ ...filter, machines: v })} />
      <Popover>
        <PopoverTrigger asChild>
          <Button variant="outline" size="sm" className="h-7 shrink-0 text-[11.5px] font-normal" data-testid="f-kind">
            <SlidersHorizontal />种类{filter.kinds.length ? ` · ${filter.kinds.length}` : ""}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-56 p-1.5">
          <KindToggles filter={filter} setFilter={setFilter} theme={theme} item={ITEM} />
        </PopoverContent>
      </Popover>
      {active && (
        <Button variant="ghost" size="sm" className="h-7 shrink-0 text-[11.5px]" onClick={clear}>
          <X />清除筛选
        </Button>
      )}
      <span className="ml-auto shrink-0 font-mono text-[11px] text-muted-foreground" data-testid="shown">
        {shown} 张卡片 · {members} 个数据节点 · 共 {total} 个实验
      </span>
    </div>
  );
}
