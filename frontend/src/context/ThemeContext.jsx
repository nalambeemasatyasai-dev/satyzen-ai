import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiRequest, getStoredToken } from "../lib/api.js";

const ThemeContext = createContext(null);
const THEME_STORAGE_KEY = "satyzen_theme";

export function ThemeProvider({ children }) {
  const [theme, setThemeState] = useState(() => {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    return saved === "dark" ? "dark" : "light";
  });

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "dark") {
      root.classList.add("dark");
    } else {
      root.classList.remove("dark");
    }
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  }, [theme]);

  const persistIfAuthenticated = useCallback((nextTheme) => {
    if (getStoredToken()) {
      apiRequest("/auth/me", {
        method: "PATCH",
        body: JSON.stringify({ theme: nextTheme }),
      }).catch(() => {
        // ignore transient network errors during theme sync
      });
    }
  }, []);

  const setTheme = useCallback(
    (nextTheme, syncRemote = true) => {
      const normalized = nextTheme === "dark" ? "dark" : "light";
      setThemeState(normalized);
      if (syncRemote) {
        persistIfAuthenticated(normalized);
      }
    },
    [persistIfAuthenticated]
  );

  const toggleTheme = useCallback(() => {
    setThemeState((prev) => {
      const next = prev === "dark" ? "light" : "dark";
      persistIfAuthenticated(next);
      return next;
    });
  }, [persistIfAuthenticated]);

  return (
    <ThemeContext.Provider value={{ theme, setTheme, toggleTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme() {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used inside ThemeProvider");
  return ctx;
}
