"use client";

export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div className="flex h-dvh items-center justify-center p-8 text-[13px]">
      <div className="max-w-xl space-y-2">
        <b>页面出错</b>
        <p className="font-mono text-muted-foreground">{error.message}</p>
        <button type="button" className="rounded-md border px-2 py-1" onClick={reset}>重试</button>
      </div>
    </div>
  );
}
