"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronsDown, ChevronsUp, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export type Snap = "half" | "full";

const HEIGHT: Record<Snap, string> = { half: "52dvh", full: "94dvh" };
const MS = 260;

/** a bottom sheet for phones: opens at half the screen, drag the bar up for full screen, down to close (the bar's
 * buttons do the same without a gesture).  modal = a backdrop that closes it on tap (filters, overview); the details
 * sheet is not modal, so the canvas above it stays usable.  Plain CSS transitions and pointer events: no animation
 * library on the tap -> sheet path (its first use cost ~150 ms of script compile on a slowed phone CPU). */
export function BottomSheet({ open, onClose, children, label, testid, modal = false, closeButton = true, initial = "half" }: {
  open: boolean; onClose: () => void; children: React.ReactNode; label: string; testid?: string; modal?: boolean;
  closeButton?: boolean; initial?: Snap;
}) {
  const [snap, setSnap] = useState<Snap>(initial);
  const [mounted, setMounted] = useState(open);
  const [shown, setShown] = useState(false);
  const [drag, setDrag] = useState<number | null>(null);         // finger offset while dragging the bar
  const start = useRef<{ y: number; t: number } | null>(null);
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {                                         // every opening starts at the initial height
    setWasOpen(open);
    if (open) {
      setSnap(initial);
      setMounted(true);
    } else {
      setShown(false);
    }
  }
  useEffect(() => {
    if (open && mounted && !shown) {
      const r = requestAnimationFrame(() => setShown(true));      // the first frame is off screen, then it slides in
      return () => cancelAnimationFrame(r);
    }
    if (!open && mounted) {
      const t = setTimeout(() => setMounted(false), MS);
      return () => clearTimeout(t);
    }
  }, [open, mounted, shown]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const onPointerDown = (e: React.PointerEvent) => {
    if ((e.target as HTMLElement).closest("button")) return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    start.current = { y: e.clientY, t: performance.now() };
    setDrag(0);
  };
  const onPointerMove = (e: React.PointerEvent) => {
    if (start.current) setDrag(e.clientY - start.current.y);
  };
  const onPointerUp = (e: React.PointerEvent) => {
    const s = start.current;
    start.current = null;
    setDrag(null);
    if (!s) return;
    const dy = e.clientY - s.y;
    const v = (dy / Math.max(1, performance.now() - s.t)) * 1000;   // px a second
    if (dy < -40 || v < -500) setSnap("full");
    else if (dy > 60 || v > 500) {
      if (snap === "full") setSnap("half");
      else onClose();
    }
  };

  if (!mounted) return null;
  const y = !shown ? "100%" : drag != null ? `${Math.max(drag, -80)}px` : "0px";
  return (
    <>
      {modal && (
        <div className={cn("fixed inset-0 z-30 bg-black/30 transition-opacity", shown ? "opacity-100" : "opacity-0")}
             style={{ transitionDuration: `${MS}ms` }} onClick={onClose} data-testid={testid ? `${testid}-backdrop` : undefined} />
      )}
      <div role="dialog" aria-label={label} data-testid={testid} data-snap={snap}
           className="fixed inset-x-0 bottom-0 z-40 flex flex-col rounded-t-2xl border-t bg-background shadow-2xl"
           style={{ height: HEIGHT[snap], transform: `translateY(${y})`,
                    transition: drag != null ? "none" : `transform ${MS}ms cubic-bezier(0.2, 0.8, 0.2, 1), height ${MS}ms cubic-bezier(0.2, 0.8, 0.2, 1)` }}>
        <div className="relative flex h-11 shrink-0 cursor-grab touch-none select-none items-center justify-center active:cursor-grabbing"
             onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp}
             data-testid="sheet-handle">
          <span className="h-1.5 w-10 rounded-full bg-muted-foreground/40" aria-hidden />
          <div className="absolute right-1 top-0 flex">
            <Button variant="ghost" size="icon" className="size-11" onClick={() => setSnap(snap === "full" ? "half" : "full")}
                    aria-label={snap === "full" ? "半屏" : "全屏"} data-testid="sheet-full">
              {snap === "full" ? <ChevronsDown /> : <ChevronsUp />}
            </Button>
            {closeButton && (
              <Button variant="ghost" size="icon" className="size-11" onClick={onClose} aria-label="关闭" data-testid="sheet-close">
                <X />
              </Button>
            )}
          </div>
        </div>
        <div className="touch-targets min-h-0 flex-1 overflow-y-auto overscroll-contain">{children}</div>
      </div>
    </>
  );
}
