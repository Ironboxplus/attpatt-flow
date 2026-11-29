// ELK in a web worker: the main thread stays free (and the old layout interactive) while a new one is computed.
import ELK from "elkjs/lib/elk.bundled.js";
import type { ElkGraph } from "./xlayout";

const elk = new ELK();

self.onmessage = async (ev: MessageEvent<{ seq: number; graph: ElkGraph }>) => {
  const { seq, graph } = ev.data;
  try {
    const r = await elk.layout(graph);
    (self as unknown as Worker).postMessage({
      seq, ok: true, width: (r as { width?: number }).width ?? 0, height: (r as { height?: number }).height ?? 0,
      children: (r.children ?? []).map((c) => ({ id: c.id, x: c.x ?? 0, y: c.y ?? 0 })),
    });
  } catch (e) {
    (self as unknown as Worker).postMessage({ seq, ok: false, error: String(e) });
  }
};
