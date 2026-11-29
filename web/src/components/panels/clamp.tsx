"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";

/** long sample text: three lines, tap to show all (no hover needed, so it works on a phone) */
export function Clamp({ children, className }: { children: React.ReactNode; className?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} data-testid="clamp"
            className={cn("block w-full cursor-pointer text-left", open ? "" : "line-clamp-3", className)}>
      {children}
    </button>
  );
}
