export interface LinkEdge { id: string; source: string; target: string }

export function lineage(edges: LinkEdge[], id: string): { up: Set<string>; down: Set<string>; edges: Set<string> } {
  const into = new Map<string, LinkEdge[]>();
  const from = new Map<string, LinkEdge[]>();
  for (const e of edges) {
    into.set(e.target, [...(into.get(e.target) ?? []), e]);
    from.set(e.source, [...(from.get(e.source) ?? []), e]);
  }
  const walk = (start: string, step: Map<string, LinkEdge[]>, key: "source" | "target") => {
    const seen = new Set<string>();
    const used = new Set<string>();
    const stack = [start];
    while (stack.length) {
      const cur = stack.pop()!;
      for (const e of step.get(cur) ?? []) {
        used.add(e.id);
        const nxt = e[key];
        if (!seen.has(nxt) && nxt !== start) {
          seen.add(nxt);
          stack.push(nxt);
        }
      }
    }
    return { seen, used };
  };
  const u = walk(id, into, "source");
  const d = walk(id, from, "target");
  return { up: u.seen, down: d.seen, edges: new Set([...u.used, ...d.used]) };
}
