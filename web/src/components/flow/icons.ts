import {
  Archive, CircleCheck, CircleDashed, CircleHelp, CircleX, FileText, Filter, FlaskConical, Gauge, Globe, ListChecks,
  LoaderCircle, MessagesSquare, Route, ScanLine, ScrollText, Split, TextCursorInput, type LucideIcon,
} from "lucide-react";
import type { Kind, Status } from "@/lib/types";

export const KIND_ICON: Record<Kind, LucideIcon> = {
  qset: ListChecks, answers: MessagesSquare, prefill: ScanLine, ptail: TextCursorInput, screen: Filter, router: Split,
  routing: Route, read: Gauge, probe: FlaskConical, report: FileText, note: ScrollText, unclassified: CircleHelp,
};

export const STATUS_ICON: Record<Status, LucideIcon> = {
  ok: CircleCheck, partial: CircleDashed, failed: CircleX, legacy: Archive, foreign: Globe, running: LoaderCircle,
};

export const STATUS_VAR: Record<Status, string> = {
  ok: "var(--st-ok)", partial: "var(--st-partial)", failed: "var(--st-failed)", legacy: "var(--st-legacy)",
  foreign: "var(--st-foreign)", running: "var(--st-running)",
};
