"use client";

import { useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import Title from "@/components/title";
import InputBar from "../components/input-bar";
import Visualization from "@/components/visualization";
import { useGenerateVegaSpecMutation } from "@/actions/mutations";

export default function Home() {
  const [submitted, setSubmitted] = useState(false);
  const {
    mutateAsync,
    data: spec,
    isPending,
    error,
    reset,
  } = useGenerateVegaSpecMutation();

  // Handle user prompt submission: trigger LLM generation with error handling
  const handleSubmit = async (value: string) => {
    setSubmitted(true);
    try {
      await mutateAsync(value);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      // Log a simple string to avoid noisy Next.js serialization warnings
      console.error(`[generate-vega-spec] ${msg}`);
    }
  };

  const mainClass = submitted
    ? "h-screen w-full flex flex-col items-center justify-between bg-white dark:bg-black p-5 gap-5"
    : "h-screen w-full flex flex-col items-center justify-center bg-white dark:bg-black p-5 gap-5";

  return (
    <div className="min-h-screen bg-zinc-50 font-sans dark:bg-black flex items-center justify-center">
      <main className={mainClass}>
        <div className="w-full max-w-4xl px-4">
          <Title />
        </div>

        {/* Visualization only visible after submit with smooth fade */}
        <AnimatePresence initial={false}>
          {submitted && (
            <motion.div
              key="viz"
              className="flex-1 w-full flex items-center justify-center px-4"
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 12 }}
              transition={{ duration: 0.25, ease: "easeOut" }}
              layout
            >
              <Visualization
                className="w-full h-full max-w-4xl"
                windowTitle="Indonesia/Kementerian Keuangan/Direktorat Jenderal Perimbangan Keuangan/APBD"
                spec={spec ?? undefined}
                loading={isPending}
                errorMessage={
                  error ? String(error.message || error) : undefined
                }
                fitToSpec={true}
              />
            </motion.div>
          )}
        </AnimatePresence>

        <motion.div className="w-full max-w-4xl px-4" layout>
          <InputBar
            submitted={submitted}
            onSubmit={(value) => {
              handleSubmit(value);
            }}
            onReset={() => {
              setSubmitted(false);
              reset();
            }}
          />
        </motion.div>
      </main>
    </div>
  );
}
