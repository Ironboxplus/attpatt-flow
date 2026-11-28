// Runs ELK on every lane (vertical order inside the lane) and places lanes and stage columns.
import ELK from "elkjs/lib/elk.bundled.js";
import type { View } from "./view";
import { elkInput, nodeHeight, placeLanes, type Placement } from "./layout";

export const COL_W = 300;
export const LANE_GAP = 36;
export const LANE_HEADER = 44;

let elk: InstanceType<typeof ELK> | null = null;

export async function runLayout(view: View): Promise<Placement> {
  elk ??= new ELK();
  const inputs = elkInput(view);
  const byId = new Map(view.nodes.map((n) => [n.id, n]));
  const laid = await Promise.all(inputs.map(async (lane) => {
    if (!lane.children.length) return { id: lane.id, height: 0, nodes: [] };
    const r = await elk!.layout({ id: lane.id, layoutOptions: lane.layoutOptions, children: lane.children, edges: lane.edges });
    return {
      id: lane.id,
      height: (r as { height?: number }).height ?? 0,
      nodes: (r.children ?? []).map((c) => {
        const v = byId.get(c.id)!;
        return { id: c.id, stage: v.stage, y: c.y ?? 0, h: nodeHeight(v) };
      }),
    };
  }));
  return placeLanes(laid, { colWidth: COL_W, gap: LANE_GAP, header: LANE_HEADER, minWidth: 820 });
}
