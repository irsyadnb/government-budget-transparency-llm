"use client";

import { useState, useRef, useEffect } from "react";
import { motion } from "framer-motion";

interface InputBarProps {
  submitted?: boolean;
  onSubmit?: (value: string) => void;
  onReset?: () => void;
}

export default function InputBar({ submitted, onSubmit }: InputBarProps) {
  const [localSubmitted, setLocalSubmitted] = useState(false);
  const isSubmitted = submitted ?? localSubmitted;

  const [inputValue, setInputValue] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  
  // Reset local state when parent resets
  useEffect(() => {
    if (submitted === false) {
      setLocalSubmitted(false);
    }
  }, [submitted]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (inputValue.trim()) {
      if (onSubmit) {
        onSubmit(inputValue.trim());
      } else {
        setLocalSubmitted(true);
        console.log("Submitted:", inputValue);
      }
      // Clear the input after submit
      setInputValue("");
    }
  };

  return (
    <div className="w-full max-w-2xl mx-auto px-4">
      <form onSubmit={handleSubmit}>
        <motion.div
          layout
          transition={{ type: "spring", stiffness: 350, damping: 30 }}
          className={`
            relative transition-opacity duration-500 ease-in-out
            ${isSubmitted ? "opacity-90" : "opacity-100"}
          `}
        >
          <input
            ref={inputRef}
            type="text"
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            placeholder="Enter your query..."
            className={`
              w-full pl-6 pr-12 py-4 text-lg
              bg-white dark:bg-gray-800
              border-2 border-gray-200 dark:border-gray-600
              rounded-xl
              outline-none
              transition-all duration-300 ease-in-ou
              focus:shadow-lg focus:shadow-blue-400/25 dark:focus:shadow-blue-500/25
              focus:ring-4 focus:ring-blue-400/10 dark:focus:ring-blue-500/10
              text-gray-800 dark:text-gray-200
              placeholder-gray-400 dark:placeholder-gray-500
            `}
          />

          {/* Right arrow submit button */}
          <button
            type="submit"
            aria-label="Submit query"
            disabled={!inputValue.trim()}
            className={`
              absolute right-2 top-1/2 -translate-y-1/2
              inline-flex items-center justify-center
              h-9 w-9 rounded-full
              bg-blue-500 text-white hover:bg-blue-600
              shadow-sm
              transition-colors
              disabled:opacity-50 disabled:cursor-not-allowed
            `}
          >
            <svg
              xmlns="http://www.w3.org/2000/svg"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              className="h-5 w-5"
            >
              <path d="M5 12h14" />
              <path d="m12 5 7 7-7 7" />
            </svg>
          </button>

          {/* Glowing background effect on focus */}
          {/* before:bg-linear-[45deg,#FF0000,#FF7300,#FFFB00,#48FF00,#00FFD5,#002BFF,#FF00C8,#FF0000] */}
          <div
            className={`
              before:content-[''] before:absolute before:z-[-1] before:w-[calc(100%+4px)] before:h-[calc(100%+4px)]
              before:-top-0.5 before:-left-0.5
              before:bg-[linear-gradient(45deg,#ff0000,#ffffff,#ff0000)]
              before:bg-size-[600%_auto]
              before:blur-md
              before:rounded-xl
              pointer-events-none
              animate-glowing
            `}
          />
        </motion.div>

        {/* Removed standalone buttons; submit via arrow icon. */}
      </form>

      <style jsx>{`
        @keyframes fade-in {
          from {
            opacity: 0;
            transform: translateY(10px);
          }
          to {
            opacity: 1;
            transform: translateY(0);
          }
        }
        .animate-fade-in {
          animation: fade-in 0.3s ease-out forwards;
        }
      `}</style>
    </div>
  );
}
