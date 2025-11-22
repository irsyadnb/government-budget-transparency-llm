"use client";

import { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import Title from "@/components/title";
import InputBar from "../components/input-bar";
import Visualization from "@/components/visualization";
import { generateVegaSpecFromPrompt, VegaSpecResponseData } from "@/actions/query";

export default function MainPage() {
  const [submitted, setSubmitted] = useState(false);
  const [responseData, setResponseData] = useState<VegaSpecResponseData | null>(null);
  const [isPending, setIsPending] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  // Handle user prompt submission: trigger LLM generation with error handling
  const handleSubmit = async (value: string) => {
    // Clear previous results immediately
    setResponseData(null);
    setError(null);
    setSubmitted(true);
    setIsPending(true);
    
    try {
      const data = await generateVegaSpecFromPrompt(value);
      // Convert any Set objects to Arrays
      const sanitizedData = JSON.parse(
        JSON.stringify(data, (key, value) =>
          value instanceof Set ? Array.from(value) : value
        )
      );
      setResponseData(sanitizedData);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(e instanceof Error ? e : new Error(String(e)));
      console.error(`[generate-vega-spec] ${msg}`);
    } finally {
      setIsPending(false);
    }
  };

  const mainClass = submitted
    ? "h-full w-full flex flex-col items-center justify-between bg-white dark:bg-black p-5 gap-5 overflow-y-auto"
    : "h-full w-full flex flex-col items-center justify-center bg-white dark:bg-black p-5 gap-5";

  return (
    <div className="min-h-screen bg-zinc-50 font-sans dark:bg-black flex items-center justify-center">
      <main className={mainClass}>
        <div className="w-full max-w-4xl px-4">
          <Title />
        </div>

        {/* Visualization and insights only visible after submit with smooth fade */}
        <AnimatePresence initial={false}>
          {submitted && (
            <motion.div
              key="viz"
              className="flex-1 w-full flex flex-col items-center justify-start px-4 gap-4 overflow-y-auto"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 12 }}
              transition={{ duration: 0.25, ease: "easeOut" }}
              layout
            >
              <Visualization
                className="w-full"
                windowTitle="Indonesia/Kementerian Keuangan/Direktorat Jenderal Perimbangan Keuangan/APBD"
                spec={responseData?.spec ?? undefined}
                loading={isPending}
                errorMessage={
                  error ? String(error.message || error) : undefined
                }
                fitToSpec={false}
              />
              
              {/* Insights Section */}
              {!isPending && !error && responseData?.insights && responseData.insights.length > 0 && (
                <motion.div
                  className="w-full max-w-4xl bg-white dark:bg-zinc-900 rounded-lg border border-zinc-200 dark:border-zinc-800 p-6 shadow-sm"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.3, delay: 0.2 }}
                >
                  <h3 className="text-lg font-semibold text-zinc-900 dark:text-zinc-100 mb-3 flex items-center gap-2">
                    <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    Insights
                  </h3>
                  <ul className="space-y-2">
                    {responseData.insights.map((insight, index) => (
                      <li
                        key={index}
                        className="flex items-start gap-3 text-sm text-zinc-700 dark:text-zinc-300"
                      >
                        <span className="shrink-0 w-6 h-6 bg-blue-100 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400 rounded-full flex items-center justify-center text-xs font-medium mt-0.5">
                          {index + 1}
                        </span>
                        <span className="flex-1 leading-relaxed">{insight}</span>
                      </li>
                    ))}
                  </ul>
                </motion.div>
              )}
              
              {/* Narrative Section (optional) */}
              {!isPending && !error && responseData?.narrative && (
                <motion.div
                  className="w-full max-w-4xl bg-zinc-50 dark:bg-zinc-900/50 rounded-lg border border-zinc-200 dark:border-zinc-800 p-5"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.3, delay: 0.25 }}
                >
                  <p className="text-sm text-zinc-600 dark:text-zinc-400 leading-relaxed">
                    {responseData.narrative}
                  </p>
                </motion.div>
              )}
            </motion.div>
          )}
        </AnimatePresence>

        <motion.div className="w-full max-w-4xl px-4" layout>
          <InputBar
            submitted={submitted}
            onSubmit={handleSubmit}
            onReset={() => {
              setSubmitted(false);
              setResponseData(null);
              setError(null);
              setIsPending(false);
            }}
          />
        </motion.div>
      </main>
    </div>
  );
}
