"use client";

import { useMemo, useState } from "react";
import { Command as CommandPrimitive } from "cmdk";
import { Folder, MessageSquareText, Search as SearchIcon } from "lucide-react";
import type { GraphDoc } from "@/lib/types";
import { buildSearch, search, type SearchItem } from "@/lib/graph/search";
import { kindColor, type Theme } from "@/lib/graph/palette";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { KIND_ICON } from "@/components/flow/icons";

const GROUP_LABEL: Record<SearchItem["kind"], string> = { node: "节点", journal: "实验记录", path: "目录与文件" };

export function SearchDialog({ doc, open, setOpen, theme, onPick }: {
  doc: GraphDoc; open: boolean; setOpen: (o: boolean) => void; theme: Theme; onPick: (nodeId: string) => void;
}) {
  const index = useMemo(() => buildSearch(doc), [doc]);
  const kindOf = useMemo(() => new Map(doc.nodes.map((n) => [n.id, n.kind])), [doc]);
  const [q, setQ] = useState("");
  const results = useMemo(() => search(index, q, 60), [index, q]);
  const groups = (["node", "journal", "path"] as const).map((k) => [k, results.filter((r) => r.kind === k)] as const)
    .filter(([, xs]) => xs.length);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="top-[18%] translate-y-0 gap-0 overflow-hidden p-0 sm:max-w-[640px]" showCloseButton={false}>
        <DialogTitle className="sr-only">搜索</DialogTitle>
        <DialogDescription className="sr-only">搜索节点、目录和实验记录</DialogDescription>
        <CommandPrimitive shouldFilter={false} className="flex flex-col" label="搜索">
          <div className="flex items-center gap-2 border-b px-3">
            <SearchIcon className="size-4 text-muted-foreground" />
            <CommandPrimitive.Input value={q} onValueChange={setQ} placeholder="搜索节点、目录、实验记录…（空格分隔多个词）"
                                    className="h-11 flex-1 bg-transparent text-[13px] outline-none placeholder:text-muted-foreground" data-testid="search-input" />
          </div>
          <CommandPrimitive.List className="scrollbar-thin max-h-[420px] overflow-y-auto p-1.5">
            {q && !results.length && <CommandPrimitive.Empty className="py-6 text-center text-[12px] text-muted-foreground">没有匹配</CommandPrimitive.Empty>}
            {!q && <div className="px-2 py-5 text-center text-[12px] text-muted-foreground">输入目录名、模型、种子或实验记录标题</div>}
            {groups.map(([k, xs]) => (
              <CommandPrimitive.Group key={k} heading={GROUP_LABEL[k]}
                                      className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:text-[10.5px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-muted-foreground">
                {xs.map((r, i) => {
                  const kind = kindOf.get(r.ref) ?? "unclassified";
                  const Icon = r.kind === "node" ? KIND_ICON[kind] : r.kind === "path" ? Folder : MessageSquareText;
                  return (
                    <CommandPrimitive.Item key={`${k}${i}${r.ref}`} value={`${k}${i}${r.ref}`}
                                           onSelect={() => { onPick(r.ref); setOpen(false); }}
                                           className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 data-[selected=true]:bg-muted">
                      <Icon className="size-3.5 shrink-0" style={{ color: r.kind === "node" ? kindColor(kind, theme) : undefined }} />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-mono text-[12px]">{r.title}</span>
                        <span className="block truncate text-[10.5px] text-muted-foreground">{r.detail}</span>
                      </span>
                    </CommandPrimitive.Item>
                  );
                })}
              </CommandPrimitive.Group>
            ))}
          </CommandPrimitive.List>
        </CommandPrimitive>
      </DialogContent>
    </Dialog>
  );
}
