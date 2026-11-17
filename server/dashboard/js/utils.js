// Small helpers used everywhere.

export const $ = (id) => document.getElementById(id);

export const fmtTime = (iso) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

// Time only if it's today, otherwise date + time.
export const fmtWhen = (iso) => {
  const d = new Date(iso);
  return d.toDateString() === new Date().toDateString()
    ? fmtTime(iso)
    : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

// "45 s", "5 min", "2 h", "3 days"
export const fmtAgo = (iso) => {
  const s = Math.max(0, Math.round((Date.now() - new Date(iso)) / 1000));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return `${Math.floor(s / 3600)} h`;
  const d = Math.floor(s / 86400);
  return `${d} day${d === 1 ? "" : "s"}`;
};

export const fmt = (v, decimals) => (v == null ? "–" : Number(v).toFixed(decimals));

// True on phone-sized screens (matches the 600px breakpoint in the CSS).
export const isNarrow = () => window.matchMedia("(max-width: 600px)").matches;
