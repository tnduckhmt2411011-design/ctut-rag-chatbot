export type ThemePreference = "system" | "light" | "dark";

export const THEME_STORAGE_KEY = "ctut.theme";
export const SIDEBAR_STORAGE_KEY = "ctut.sidebar";

const NEXT_THEME: Record<ThemePreference, ThemePreference> = {
  system: "light",
  light: "dark",
  dark: "system",
};

const THEME_LABELS: Record<ThemePreference, "Theo hệ thống" | "Sáng" | "Tối"> = {
  system: "Theo hệ thống",
  light: "Sáng",
  dark: "Tối",
};

/** Parses a raw stored theme preference, falling back to `"system"` for unknown values. */
export function parseThemePreference(raw: string | null): ThemePreference {
  if (raw === "light" || raw === "dark") {
    return raw;
  }
  return "system";
}

/** Cycles the theme preference: `system -> light -> dark -> system`. */
export function nextThemePreference(current: ThemePreference): ThemePreference {
  return NEXT_THEME[current];
}

/** Returns the Vietnamese UI label for a theme preference. */
export function themeLabel(p: ThemePreference): "Theo hệ thống" | "Sáng" | "Tối" {
  return THEME_LABELS[p];
}

/** Returns true only when the stored sidebar state equals `"collapsed"`. */
export function parseSidebarCollapsed(raw: string | null): boolean {
  return raw === "collapsed";
}

/**
 * ES5 inline init script executed before hydration to apply persisted theme and
 * sidebar preferences onto `document.documentElement.dataset` without FOUC.
 */
export const PREFS_INIT_SCRIPT =
  "(function(){try{" +
  "var d=document.documentElement.dataset;" +
  `var t=localStorage.getItem(${JSON.stringify(THEME_STORAGE_KEY)});` +
  'if(t==="light"||t==="dark"){d.theme=t;}' +
  `var s=localStorage.getItem(${JSON.stringify(SIDEBAR_STORAGE_KEY)});` +
  'if(s==="collapsed"){d.sidebar="collapsed";}' +
  "}catch(e){}})();";
