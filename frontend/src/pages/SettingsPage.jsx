import React, { useEffect, useState } from "react";
import { Moon, Save, Sun } from "lucide-react";
import { ModelSelector } from "../components/ui/ModelSelector.jsx";
import { useToast } from "../components/ui/ToastContext.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { useTheme } from "../context/ThemeContext.jsx";
import { apiRequest } from "../lib/api.js";
import { fetchModelsCatalog, pickInitialModel } from "../lib/models.js";
import "./SettingsPage.css";

const COMMON_TIMEZONES = [
  "UTC",
  "Asia/Kolkata",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Tokyo",
];

export function SettingsPage() {
  const { user, refreshUser } = useAuth();
  const { theme, setTheme } = useTheme();
  const { pushToast } = useToast();

  const [fullName, setFullName] = useState(user?.full_name || "");
  const [timezone, setTimezone] = useState(user?.timezone || "Asia/Kolkata");
  const [preferredModel, setPreferredModel] = useState(user?.preferred_model || "");
  const [models, setModels] = useState([]);
  const [modelsLoading, setModelsLoading] = useState(true);
  const [modelsError, setModelsError] = useState(null);
  const [saving, setSaving] = useState(false);

  const loadModels = async (refresh = false) => {
    setModelsLoading(true);
    setModelsError(null);
    try {
      const catalog = await fetchModelsCatalog(refresh);
      setModels(catalog.models);
      if (catalog.error) setModelsError(catalog.error);
      setPreferredModel((prev) => pickInitialModel(prev || user?.preferred_model, catalog));
    } catch (err) {
      setModels([]);
      setModelsError(err instanceof Error ? err.message : "Failed to load models from Groq");
    } finally {
      setModelsLoading(false);
    }
  };

  useEffect(() => {
    loadModels(false);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      const payload = {
        full_name: fullName.trim(),
        timezone,
        preferred_model: preferredModel,
        theme,
      };
      await apiRequest("/auth/me", {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      await refreshUser();
      pushToast("Settings saved!", "success");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Save failed", "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container page-container--narrow">
        <div className="page-header">
          <div>
            <h1 className="page-title">Settings</h1>
            <p className="page-subtitle">
              Configure your profile, scheduling timezone, AI model defaults, and notification preferences.
            </p>
          </div>
        </div>

        <form onSubmit={handleSave} className="settings-form">
          <div className="card settings-section">
            <div className="settings-section__head">
              <h2 className="settings-section__title">Profile & Scheduling Timezone</h2>
              <p className="settings-section__sub">
                Used for personalizing email signatures, workflows, and calendar event dates.
              </p>
            </div>

            <div className="settings-grid-2">
              <div className="field-group">
                <label className="field-label">Full Name</label>
                <input
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="input"
                />
              </div>

              <div className="field-group">
                <label className="field-label">Scheduling Timezone</label>
                <select
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                  className="select"
                >
                  {COMMON_TIMEZONES.map((tz) => (
                    <option key={tz} value={tz}>
                      {tz}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>

          <div className="card settings-section">
            <div className="settings-section__head">
              <h2 className="settings-section__title">Appearance</h2>
              <p className="settings-section__sub">
                Choose between Indigo Midnight (Dark) and Pastel Lavender Daylight (Light).
              </p>
            </div>

            <div className="theme-cards">
              <button
                type="button"
                onClick={() => setTheme("dark")}
                className={`theme-choice ${theme === "dark" ? "theme-choice--active" : ""}`}
              >
                <div className="theme-choice__swatch theme-choice__swatch--dark" />
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: "5px", fontSize: "0.82rem", fontWeight: 600 }}>
                    <Moon size={13} />
                    <span>Dark Mode</span>
                  </div>
                  <div style={{ fontSize: "0.71rem", color: "var(--text-muted)" }}>
                    Midnight indigo workspace
                  </div>
                </div>
              </button>

              <button
                type="button"
                onClick={() => setTheme("light")}
                className={`theme-choice ${theme === "light" ? "theme-choice--active" : ""}`}
              >
                <div className="theme-choice__swatch theme-choice__swatch--light" />
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: "5px", fontSize: "0.82rem", fontWeight: 600 }}>
                    <Sun size={13} />
                    <span>Light Mode</span>
                  </div>
                  <div style={{ fontSize: "0.71rem", color: "var(--text-muted)" }}>
                    Pastel lavender, blue & white
                  </div>
                </div>
              </button>
            </div>
          </div>

          <div className="card settings-section">
            <div className="settings-section__head">
              <h2 className="settings-section__title">Default AI Model</h2>
              <p className="settings-section__sub">
                Models are retrieved dynamically from your active GroqCloud account.
              </p>
            </div>

            <div className="field-group">
              <label className="field-label">Default Groq Model</label>
              <ModelSelector
                models={models}
                selectedModel={preferredModel}
                onSelect={(id) => setPreferredModel(id)}
                onRefresh={() => loadModels(true)}
                loading={modelsLoading}
                error={modelsError}
                fullWidth
                alignLeft
              />
              {modelsError && (
                <span style={{ fontSize: "0.73rem", color: "var(--danger)" }}>{modelsError}</span>
              )}
            </div>
          </div>

          <div className="settings-footer">
            <button type="submit" disabled={saving} className="btn btn-primary btn-lg settings-save-btn">
              <Save size={15} />
              <span>{saving ? "Saving..." : "Save Settings"}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
