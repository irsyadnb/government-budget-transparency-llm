"use client";

import { cn } from "@/lib/utils";
import { useEffect, useRef, useState } from "react";
import type { VisualizationSpec } from "vega-embed";
import type { View } from "vega";
import vegaEmbed from "vega-embed";

interface VisualizationProps extends React.HTMLAttributes<HTMLDivElement> {
  className?: string;
  /** Optional title shown in the center of the title bar */
  windowTitle?: string;
  /** If true, the window height shrinks to fit the visualization. If false, viz fills available height */
  fitToSpec?: boolean;
  /** Vega or Vega-Lite specification JSON received from an API */
  spec?: VisualizationSpec;
  /** When true, show a spinner in the content area */
  loading?: boolean;
  /** Optional error string to display in the content area */
  errorMessage?: string | null;
}

export default function Visualization({
  className,
  windowTitle,
  children,
  fitToSpec = true,
  spec: specProp,
  loading = false,
  errorMessage,
  ...props
}: VisualizationProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [error, setError] = useState<string | null>(null);
  // You can hook a spinner later using local state if desired

  useEffect(() => {
    // Only embed when we have a spec provided from outside
    if (!specProp) return;
    if (!containerRef.current) return;
    let view: View | undefined;
    vegaEmbed(containerRef.current, specProp, {
      actions: false,
      renderer: "canvas",
      theme: "dark",
      // Suppress Vega's internal console logs to avoid Next.js RSC serialization issues
      logLevel: 0,
    })
      .then((res) => {
        view = res.view;
        // Clear any previous internal error once rendering succeeds
        setError(null);
      })
      .catch((e: unknown) => {
        const message =
          typeof e === "object" && e && "message" in e
            ? String((e as { message: unknown }).message)
            : String(e);
        // Log only strings to avoid RSC serializing complex objects (like Set)
        console.error("Vega embed error:", message);
        setError(message || "Failed to render visualization.");
      });

    return () => {
      try {
        view?.finalize?.();
      } catch {
        // ignore
      }
    };
    // We intentionally ignore prop changes except for the spec reference
  }, [specProp]);

  return (
    <div
      className={cn(
        "flex flex-col rounded-xl bg-white/40 backdrop-blur-md border border-gray-200/70 shadow-[0_10px_30px_rgba(2,6,23,0.2)] overflow-hidden",
        className,
        fitToSpec ? "h-fit" : "h-full"
      )}
      {...props}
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
          fitToSpec ? undefined : "flex-1 overflow-auto min-h-0"
        )}
      >
        {loading ? (
          <div
            className={cn(
              "w-full flex items-center justify-center",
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
        ) : specProp ? (
          <div
            ref={containerRef}
            className={cn("w-full", fitToSpec ? undefined : "h-full")}
          />
        ) : null}

        {/* Keep rendering any children below the chart if provided */}
        {children}
      </div>
    </div>
  );
}
