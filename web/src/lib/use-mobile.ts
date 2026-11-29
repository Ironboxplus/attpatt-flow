"use client";

import { useSyncExternalStore } from "react";

// a phone: below Tailwind's md breakpoint (768 px), portrait or landscape (844 x 390 is a phone held sideways)
const QUERY = "(max-width: 767px), (max-height: 500px) and (pointer: coarse)";

function subscribe(cb: () => void): () => void {
  const m = window.matchMedia(QUERY);
  m.addEventListener("change", cb);
  return () => m.removeEventListener("change", cb);
}

export function useIsMobile(): boolean {
  return useSyncExternalStore(subscribe, () => window.matchMedia(QUERY).matches, () => false);
}
