// Runs the ELK layout of the experiment view in a web worker; only the latest request is answered.
import type { XView } from "./xview";
import { elkGraph, placement, type ElkResult, type Placement } from "./xlayout";

let worker: Worker | null = null;
let seq = 0;
const waiting = new Map<number, { resolve: (r: ElkResult) => void; reject: (e: Error) => void }>();

function getWorker(): Worker {
  if (!worker) {
    worker = new Worker(new URL("./elk.worker.ts", import.meta.url), { type: "module" });
    worker.onmessage = (ev: MessageEvent<{ seq: number; ok: boolean; error?: string } & ElkResult>) => {
      const w = waiting.get(ev.data.seq);
      if (!w) return;
      waiting.delete(ev.data.seq);
      if (ev.data.ok) w.resolve(ev.data);
      else w.reject(new Error(ev.data.error ?? "layout failed"));
    };
  }
  return worker;
}

export async function runLayout(view: XView): Promise<Placement | null> {
  const id = ++seq;
  const graph = elkGraph(view);
  for (const [k, w] of waiting) {                 // an older request is not needed any more
    waiting.delete(k);
    w.reject(new Error("superseded"));
  }
  const r = await new Promise<ElkResult>((resolve, reject) => {
    waiting.set(id, { resolve, reject });
    getWorker().postMessage({ seq: id, graph });
  }).catch((e: Error) => (e.message === "superseded" ? null : Promise.reject(e)));
  if (!r || id !== seq) return null;
  return placement(view, r);
}
