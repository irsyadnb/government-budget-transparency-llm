"use client";

import { cn } from "@/lib/utils";
import { useEffect, useRef, useState } from "react";
import vegaEmbed from "vega-embed";

interface VisualizationProps {
  className?: string;
  windowTitle?: string;
  fitToSpec?: boolean;
  spec?: any;
  loading?: boolean;
  errorMessage?: string | null;
}

export default function Visualization({
  className,
  windowTitle,
  fitToSpec = true,
  spec,
  loading = false,
  errorMessage,
}: VisualizationProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [error, setError] = useState<string | null>(null);
  const viewRef = useRef<any>(null);

  useEffect(() => {
    // Clean up previous visualization when spec changes or is cleared
    if (viewRef.current) {
      try {
        viewRef.current.finalize?.();
        viewRef.current = null;
      } catch {
        // ignore
      }
    }
    
    // Clear the container
    if (containerRef.current) {
      containerRef.current.innerHTML = '';
    }

    if (!spec || !containerRef.current) return;

    let isMounted = true;

    (async () => {
      try {
        const res = await vegaEmbed(containerRef.current!, spec, {
          actions: false,
          renderer: "canvas",
          theme: "dark",
          logLevel: 0,
        });

        if (isMounted) {
          viewRef.current = res.view;
          setError(null);
        }
      } catch (e: unknown) {
        if (isMounted) {
          const message =
            typeof e === "object" && e && "message" in e
              ? String((e as { message: unknown }).message)
              : String(e);
          console.error("Vega embed error:", message);
          setError(message || "Failed to render visualization.");
        }
      }
    })();

    return () => {
      isMounted = false;
      try {
        viewRef.current?.finalize?.();
      } catch {
        // ignore
      }
    };
  }, [spec]);

  return (
    <div
      className={cn(
        "flex flex-col rounded-xl bg-white/40 backdrop-blur-md border border-gray-200/70 shadow-[0_10px_30px_rgba(2,6,23,0.2)] overflow-y-scroll",
        className,
        fitToSpec ? "h-fit" : "h-full"
      )}
    >
      {/* Title bar */}
      <div className="flex items-center gap-3 px-3 h-10 shrink-0 bg-[rgb(49,45,42)]">
        <div className="flex items-center gap-2">
          <span className="w-3.5 h-3.5 rounded-full bg-[#ff5f56] shadow-inner" />
          <span className="w-3.5 h-3.5 rounded-full bg-[#ffbd2e] shadow-inner" />
          <span className="w-3.5 h-3.5 rounded-full bg-[#27c93f] shadow-inner" />
        </div>

        <div className="flex-1 text-center text-xs font-medium text-gray-200 select-none">
          {windowTitle}
        </div>

        {/* spacer to keep the title centered visually */}
        <div className="w-8" />
      </div>

      {/* Content */}
      <div
        className={cn(
          "p-4 bg-[rgb(30,30,30)] text-gray-100",
          fitToSpec ? "min-h-[400px]" : "flex-1 overflow-auto min-h-[500px]"
        )}
      >
        {loading ? (
          <div
            className={cn(
              "w-full flex items-center justify-center py-20",
              fitToSpec ? undefined : "h-full"
            )}
          >
            <div className="flex items-center gap-3 text-sm text-gray-300">
              <span className="inline-block h-4 w-4 rounded-full border-2 border-gray-500 border-t-transparent animate-spin" />
              Generating chart…
            </div>
          </div>
        ) : errorMessage || error ? (
          <div className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            {errorMessage || error}
          </div>
        ) : spec ? (
          <div
            ref={containerRef}
            className={cn("w-full", fitToSpec ? undefined : "h-full")}
          />
        ) : (
          <div className="w-full flex items-center justify-center py-20 text-gray-500 text-sm">
            No visualization available
          </div>
        )}
      </div>
    </div>
  );
}