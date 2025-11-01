"use client";

import {
  useMutation,
  UseMutationOptions,
  useQueryClient,
} from "@tanstack/react-query";
import type { GeneratedVegaSpec } from "@/actions/query";
import { generateVegaSpecFromPrompt } from "@/actions/query";

// Mutation version: semantically correct for user-triggered generation via POST
export function useGenerateVegaSpecMutation(
  options?: UseMutationOptions<GeneratedVegaSpec, Error, string>
) {
  const queryClient = useQueryClient();
  return useMutation<GeneratedVegaSpec, Error, string>({
    mutationKey: ["generate-vega-spec"],
    mutationFn: (prompt: string) => generateVegaSpecFromPrompt(prompt),
    onSuccess: (data, prompt, context, mutation) => {
      // Optionally cache by prompt so queries could reuse it later
      queryClient.setQueryData(["generate-vega-spec", prompt], data);
      options?.onSuccess?.(data, prompt, context, mutation);
    },
    onError: (err, variables, context, mutation) => {
      options?.onError?.(err, variables, context, mutation);
    },
    onSettled: (data, error, variables, context, mutation) => {
      options?.onSettled?.(data, error, variables, context, mutation);
    },
  });
}
