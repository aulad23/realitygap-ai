"use client";

import { useCallback, useEffect, useState } from "react";
import { toApiError, type ApiError } from "@/lib/api";

interface Settled<T> {
  source: () => Promise<T>;
  data: T | null;
  error: ApiError | null;
}

export interface AsyncState<T> {
  data: T | null;
  error: ApiError | null;
  /** True until the first result for the current `fn` has arrived. */
  loading: boolean;
  /** Re-run `fn` keeping the previous data on screen. */
  reload: () => void;
}

/**
 * Runs `fn` on mount and whenever `fn` changes (wrap it in useCallback).
 * Never sets state synchronously inside the effect.
 */
export function useAsync<T>(fn: () => Promise<T>): AsyncState<T> {
  const [settled, setSettled] = useState<Settled<T> | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    fn().then(
      (data) => {
        if (!cancelled) setSettled({ source: fn, data, error: null });
      },
      (e: unknown) => {
        if (cancelled) return;
        // Keep previously loaded data for this `fn` visible when a refresh fails.
        setSettled((prev) => ({
          source: fn,
          data: prev && prev.source === fn ? prev.data : null,
          error: toApiError(e),
        }));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [fn, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const current = settled && settled.source === fn ? settled : null;
  return {
    data: current?.data ?? null,
    error: current?.error ?? null,
    loading: current === null,
    reload,
  };
}
