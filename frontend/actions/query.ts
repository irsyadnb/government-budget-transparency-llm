"use client";

import { useQuery, UseQueryOptions } from "@tanstack/react-query";
import type { VisualizationSpec } from "vega-embed";

// The LLM returns a Vega/Vega-Lite spec we can render directly
export type GeneratedVegaSpec = VisualizationSpec;

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

// Endpoint path for LLM-based chart generation. Adjust to match your backend.
const LLM_VEGA_SPEC_PATH = "/vega-spec";

// Generate a Vega/Vega-Lite spec from a natural-language prompt using your LLM backend
export async function generateVegaSpecFromPrompt(
  prompt: string
): Promise<GeneratedVegaSpec> {
  if (!API_BASE) {
    throw new Error(
      "Missing NEXT_PUBLIC_API_BASE_URL. Set it in your environment to point to the backend API."
    );
  }
  const url = new URL(LLM_VEGA_SPEC_PATH, API_BASE);

  const res = await fetch(url.toString(), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    // include credentials/headers here if your backend requires auth
    body: JSON.stringify({ prompt }),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`Failed to generate chart spec: ${res.status} ${text}`);
  }
  return (await res.json()) as GeneratedVegaSpec;
}

export function useGenerateVegaSpec(
  prompt: string | null,
  options?: Omit<
    UseQueryOptions<GeneratedVegaSpec, Error>,
    "queryKey" | "queryFn"
  >
) {
  return useQuery<GeneratedVegaSpec, Error>({
    queryKey: ["generate-vega-spec", prompt],
    queryFn: () => generateVegaSpecFromPrompt(prompt as string),
    enabled: !!prompt, // only run when we have a prompt
    staleTime: 60_000,
    retry: 1,
    ...options,
  });
}

// Mutation version: semantically correct for user-triggered generation via POST
// Mutation moved to actions/mutations.ts
