// Small helpers used everywhere.

export const $ = (id) => document.getElementById(id);

export const fmtTime = (iso) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export const fmt = (v, decimals) => (v == null ? "–" : Number(v).toFixed(decimals));

// True on phone-sized screens (matches the 600px breakpoint in the CSS).
export const isNarrow = () => window.matchMedia("(max-width: 600px)").matches;
