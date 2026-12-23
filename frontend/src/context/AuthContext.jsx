import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiRequest, getStoredToken, setStoredToken } from "../lib/api.js";
import { useTheme } from "./ThemeContext.jsx";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const { theme, setTheme } = useTheme();

  const refreshUser = useCallback(async () => {
    const token = getStoredToken();
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      const me = await apiRequest("/auth/me");
      setUser(me);
      // Respect user's explicit local browser theme first; only apply server theme when none exists locally
      const localSaved = localStorage.getItem("satyzen_theme");
      if (!localSaved && (me.theme === "dark" || me.theme === "light")) {
        setTheme(me.theme, false);
      }
    } catch {
      setStoredToken(null);
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, [setTheme]);

  useEffect(() => {
    refreshUser();
  }, [refreshUser]);

  const login = async (email, password, rememberMe = true) => {
    const res = await apiRequest("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    setStoredToken(res.access_token, rememberMe);
    setUser(res.user);
    // Keep the active Light/Dark theme the user picked on Login and persist it silently
    const currentTheme = localStorage.getItem("satyzen_theme") || theme;
    if ((currentTheme === "dark" || currentTheme === "light") && res.user.theme !== currentTheme) {
      apiRequest("/auth/me", {
        method: "PATCH",
        body: JSON.stringify({ theme: currentTheme }),
      }).catch(() => {});
    }
  };

  const register = async (email, fullName, password, rememberMe = true) => {
    const res = await apiRequest("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, full_name: fullName, password }),
    });
    setStoredToken(res.access_token, rememberMe);
    setUser(res.user);
    const currentTheme = localStorage.getItem("satyzen_theme") || theme;
    if ((currentTheme === "dark" || currentTheme === "light") && res.user.theme !== currentTheme) {
      apiRequest("/auth/me", {
        method: "PATCH",
        body: JSON.stringify({ theme: currentTheme }),
      }).catch(() => {});
    }
  };

  const logout = () => {
    setStoredToken(null);
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
