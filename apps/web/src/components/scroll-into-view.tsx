"use client";

import { useEffect, useRef } from "react";

/** Scrolls its position into view once, so the reader lands on what just changed. */
export function ScrollIntoView() {
  const marker = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    marker.current?.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
  }, []);

  return <span ref={marker} aria-hidden />;
}
