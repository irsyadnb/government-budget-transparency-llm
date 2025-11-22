"use client"

import type { VisualizationSpec } from "vega-embed";

// The LLM returns a Vega/Vega-Lite spec we can render directly
export type GeneratedVegaSpec = VisualizationSpec;

// Full response data including spec, narrative, and insights
export interface VegaSpecResponseData {
  spec: GeneratedVegaSpec;
  narrative: string | null;
  insights: string[] | null;
  status: string;
  query_metadata?: any;
}

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

// Endpoint path for LLM-based chart generation. API_BASE already includes `/api`.
const LLM_VEGA_SPEC_PATH = "/api/vega-spec";

// API response type from backend
interface VegaSpecResponse {
  spec: GeneratedVegaSpec | null;
  narrative: string | null;
  insights: string[] | null;
  status: string;
  error: string | null;
  query_metadata?: any;
}

// Generate a Vega/Vega-Lite spec from a natural-language prompt using your LLM backend
export async function generateVegaSpecFromPrompt(
  prompt: string
): Promise<VegaSpecResponseData> {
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
  
  const data = (await res.json()) as VegaSpecResponse;
  
  // Handle different response statuses
  if (data.status === "rejected" || data.error) {
    throw new Error(data.error || "Query tidak dapat dipenuhi");
  }
  
  if (data.status === "no_data") {
    throw new Error(data.narrative || "Tidak ada data yang tersedia untuk query ini");
  }
  
  if (!data.spec) {
    throw new Error("Tidak ada visualisasi yang dihasilkan");
  }
  
  return {
    spec: data.spec,
    narrative: data.narrative,
    insights: data.insights,
    status: data.status,
    query_metadata: data.query_metadata
  };
}
// Only the `generateVegaSpecFromPrompt` function is exported now; the
// page will call it directly and manage local loading/error state.
