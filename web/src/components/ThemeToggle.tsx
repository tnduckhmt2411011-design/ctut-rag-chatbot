"use client";

import { MonitorIcon, MoonIcon, SunIcon } from "@/components/Icons";
import { type ThemePreference, themeLabel } from "@/lib/preferences";

interface ThemeToggleProps {
  theme: ThemePreference;
  onCycle: () => void;
  compact: boolean;
}

/** Sidebar button that cycles through system, light, and dark themes. */
export function ThemeToggle({ theme, onCycle, compact }: ThemeToggleProps) {
  const fullLabel = `Giao diện: ${themeLabel(theme)}`;

  return (
    <button
      type="button"
      className="theme-toggle-btn"
      aria-label={fullLabel}
      title={fullLabel}
      onClick={onCycle}
    >
      {theme === "light" ? (
        <SunIcon size={16} />
      ) : theme === "dark" ? (
        <MoonIcon size={16} />
      ) : (
        <MonitorIcon size={16} />
      )}
      {!compact && <span className="theme-toggle-label">{fullLabel}</span>}
    </button>
  );
}
