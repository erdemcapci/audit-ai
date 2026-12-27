import { useState } from "react";

/** Keeps a small piece of view state for the session, per project. */
export function useSessionState<T>(key: string, initial: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => {
    const saved = sessionStorage.getItem(key);
    return saved ? (JSON.parse(saved) as T) : initial;
  });
  return [value, (next: T) => { setValue(next); sessionStorage.setItem(key, JSON.stringify(next)); }];
}
