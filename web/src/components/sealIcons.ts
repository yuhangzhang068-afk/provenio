/** Seal DS 原创线性图标（与 docs/design/icons/*.svg 同源路径数据，1.5px 方头）。 */

export const SEAL_ICONS = {
  "seal": `<path d="M12 2.5 20 7v10l-8 4.5L4 17V7l8-4.5Z"/><path d="M12 8v8M8.5 12h7"/>`,
  "seal-verified": `<path d="M12 2.5 20 7v10l-8 4.5L4 17V7l8-4.5Z"/><path d="m8 12 2.7 2.7L16.5 9"/>`,
  "seal-stale": `<path d="M12 2.5 20 7v10l-8 4.5L4 17V7l8-4.5Z"/><path d="M12 7.5v5M12 15.5v1.5"/>`,
  "seal-conflict": `<path d="M12 2.5 20 7v10l-8 4.5L4 17V7l8-4.5Z"/><path d="m9 9 6 6M15 9l-6 6"/>`,
  "seal-unbound": `<path d="M12 2.5 20 7v10l-8 4.5L4 17V7l8-4.5Z"/><circle cx="12" cy="12" r="2.5"/>`,
  "trace-band": `<path d="M3 12h4l2-4 3 8 2-4h7"/><circle cx="3" cy="12" r="1"/><circle cx="21" cy="12" r="1"/>`,
  "ledger": `<path d="M6 3h12v18H6z"/><path d="M9 8h6M9 12h6M9 16h4"/>`,
  "split-read": `<path d="M4 4h7v16H4zM13 4h7v16h-7z"/><path d="M7 8h1M16 8h1M16 12h1"/>`,
  "chain-of-custody": `<circle cx="6" cy="18" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="18" cy="6" r="2"/><path d="m7.5 16.5 3-3M13.5 10.5l3-3"/>`,
  "pipeline": `<path d="M3 7h5v10H3zM10 7h4v10h-4zM17 7h4v10h-4z"/><path d="M8 12h2M14 12h3"/>`,
  "gallery": `<path d="M3 5h18v14H3z"/><path d="m5 16 4-5 3 3 2-2 5 4"/><circle cx="16.5" cy="8.5" r="1"/>`,
  "dossier": `<path d="M4 5h9l2 2h5v12H4z"/><path d="M8 11h8M8 15h5"/>`,
  "reader": `<path d="M4 5h6a2 2 0 0 1 2 2v12a3 3 0 0 0-3-3H4zM20 5h-6a2 2 0 0 0-2 2v12a3 3 0 0 1 3-3h5z"/>`,
  "publication": `<path d="M6 3h12v18H6z"/><path d="M9 7h6M9 11h6M9 15h4"/><path d="M15 18h2"/>`,
  "drag-drop": `<path d="M4 15v4h16v-4"/><path d="M12 3v11M8 10l4 4 4-4"/>`,
  "check-square": `<path d="M4 4h16v16H4z"/><path d="m8 12 3 3 5-6"/>`,
  "chevron-down": `<path d="m6 9 6 6 6-6"/>`,
  "tab": `<path d="M3 7h8l2 2h8v10H3z"/>`,
  "drawer": `<path d="M4 5h16v14H4z"/><path d="M15 5v14M8 10h4M8 14h4"/>`,
  "toast": `<path d="M4 8h16v10H4z"/><path d="M8 8V6h8v2M8 13h5"/>`,
  "dialog": `<path d="M4 5h16v11H4z"/><path d="M8 19h8M12 16v3"/>`,
  "empty": `<circle cx="12" cy="12" r="8"/><path d="M8 14c1.2 1.5 2.5 2 4 2s2.8-.5 4-2"/>`,
  "loading": `<path d="M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8"/>`,
  "error": `<path d="M12 3 22 20H2z"/><path d="M12 9v5M12 17v.5"/>`,
  "offline": `<path d="M3 6 21 18M5 9a12 12 0 0 1 4-2M9 13a6 6 0 0 1 3-1.5M12 18h.01"/><path d="M15 11a8 8 0 0 1 3 2"/>`,
  "keyboard": `<path d="M3 6h18v12H3z"/><path d="M6 10h1M9 10h1M12 10h1M15 10h1M7 14h10"/>`,
  "backup": `<path d="M4 5h16v14H4z"/><path d="M8 9h8M8 13h8M12 5v14"/>`,
  "audit": `<path d="M6 3h12v18H6z"/><path d="m9 11 2 2 4-4M9 17h6"/>`,
} as const;

export type SealIconName = keyof typeof SEAL_ICONS;
