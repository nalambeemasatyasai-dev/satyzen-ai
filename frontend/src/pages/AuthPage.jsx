import React, { useState } from "react";
import {
  ArrowRight,
  Eye,
  EyeOff,
  Lock,
  Mail,
  Moon,
  ShieldCheck,
  Sun,
  User,
  UserPlus,
} from "lucide-react";
import robotHeroImg from "../assets/satyzen-robot-hero.jpg";
import { SatyzenLogoMark } from "../components/ui/SatyzenLogoMark.jsx";
import { useToast } from "../components/ui/ToastContext.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { useTheme } from "../context/ThemeContext.jsx";
import "./AuthPage.css";

const REMEMBERED_EMAIL_KEY = "satyzen_remembered_email";

export function AuthPage() {
  const { login, register } = useAuth();
  const { theme, setTheme } = useTheme();
  const { pushToast } = useToast();

  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState(() => localStorage.getItem(REMEMBERED_EMAIL_KEY) || "");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [rememberMe, setRememberMe] = useState(true);
  const [showPassword, setShowPassword] = useState(false);
  const [showResetHelp, setShowResetHelp] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }
    if (mode === "register" && fullName.trim().length < 2) {
      setError("Full name must be at least 2 characters.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }

    setSubmitting(true);
    try {
      if (rememberMe) {
        localStorage.setItem(REMEMBERED_EMAIL_KEY, trimmedEmail);
      } else {
        localStorage.removeItem(REMEMBERED_EMAIL_KEY);
      }

      if (mode === "login") {
        await login(trimmedEmail, password, rememberMe);
        pushToast("Welcome back to Satyzen AI", "success");
      } else {
        await register(trimmedEmail, fullName.trim(), password, rememberMe);
        pushToast("Account created! Welcome to Satyzen AI", "success");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="auth-page"
      style={{
        "--auth-scene-img": `url(${robotHeroImg})`,
      }}
    >
      {/* Top Minimal Header */}
      <header className="auth-topbar">
        <div className="auth-brand">
          <SatyzenLogoMark size={30} />
          <span className="auth-brand__name">Satyzen AI</span>
        </div>

        <div className="auth-theme-pill" role="group" aria-label="Color theme toggle">
          <button
            type="button"
            onClick={() => setTheme("light")}
            className={`auth-theme-pill__btn ${theme === "light" ? "auth-theme-pill__btn--active" : ""}`}
            title="Light mode"
            aria-label="Light mode"
          >
            <Sun size={15} />
          </button>
          <button
            type="button"
            onClick={() => setTheme("dark")}
            className={`auth-theme-pill__btn ${theme === "dark" ? "auth-theme-pill__btn--active" : ""}`}
            title="Dark mode"
            aria-label="Dark mode"
          >
            <Moon size={15} />
          </button>
        </div>
      </header>

      {/* Main Split Stage: Robot Mascot Scene Left + Floating Sign-In Card Right */}
      <main className="auth-stage">
        <div className="auth-mobile-hero">
          <img
            src={robotHeroImg}
            alt="Friendly 3D Satyzen AI robot with floating Gmail, Google Calendar, tasks, and workflow icons"
            className="auth-mobile-hero__img"
          />
        </div>

        <div className="auth-hero-spacer" aria-hidden="true" />

        <section className="auth-card-wrap">
          <div className="auth-card animate-enter">
            <div className="auth-card__brand">
              <SatyzenLogoMark size={34} />
              <span className="auth-card__brand-title">Satyzen AI</span>
            </div>

            <p className="auth-card__subtitle">
              {mode === "login" ? "Sign in to continue" : "Create your workspace account"}
            </p>
            <p className="auth-card__tagline">Your AI. Your Work. Executed.</p>

            {/* Underline Navigation Tabs */}
            <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
              <button
                type="button"
                role="tab"
                aria-selected={mode === "login"}
                onClick={() => {
                  setMode("login");
                  setError(null);
                  setShowResetHelp(false);
                }}
                className={`auth-tab ${mode === "login" ? "auth-tab--active" : ""}`}
              >
                <User size={14} />
                <span>Sign In</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === "register"}
                onClick={() => {
                  setMode("register");
                  setError(null);
                  setShowResetHelp(false);
                }}
                className={`auth-tab ${mode === "register" ? "auth-tab--active" : ""}`}
              >
                <UserPlus size={14} />
                <span>Create Account</span>
              </button>
            </div>

            {error && (
              <div className="alert alert--error" style={{ marginBottom: "14px" }} role="alert">
                <span>{error}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="auth-form" noValidate>
              {mode === "register" && (
                <div className="auth-input-wrap">
                  <User size={16} className="auth-input-icon" />
                  <input
                    id="auth-fullname"
                    type="text"
                    required
                    minLength={2}
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Full name"
                    aria-label="Full name"
                    className="input auth-input auth-input--padded"
                  />
                </div>
              )}

              <div className="auth-input-wrap">
                <Mail size={16} className="auth-input-icon" />
                <input
                  id="auth-email"
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="Email address"
                  aria-label="Email address"
                  className="input auth-input auth-input--padded"
                />
              </div>

              <div className="auth-input-wrap">
                <Lock size={16} className="auth-input-icon" />
                <input
                  id="auth-password"
                  type={showPassword ? "text" : "password"}
                  required
                  minLength={8}
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Password"
                  aria-label="Password"
                  className="input auth-input auth-input--padded auth-input--right"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((s) => !s)}
                  className="auth-eye-btn"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  title={showPassword ? "Hide password" : "Show password"}
                >
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>

              <div className="auth-options-row">
                <label className="auth-remember">
                  <input
                    type="checkbox"
                    checked={rememberMe}
                    onChange={(e) => setRememberMe(e.target.checked)}
                  />
                  <span>Remember me</span>
                </label>

                {mode === "login" && (
                  <button
                    type="button"
                    onClick={() => setShowResetHelp((s) => !s)}
                    className="auth-help-link"
                  >
                    Forgot password?
                  </button>
                )}
              </div>

              {showResetHelp && (
                <div className="auth-reset-note">
                  Self-service password reset email is not configured on this backend. Switch to{" "}
                  <strong>Create Account</strong> to register a workspace account or contact your
                  administrator.
                </div>
              )}

              <button type="submit" disabled={submitting} className="auth-submit-btn">
                <span>
                  {submitting
                    ? mode === "login"
                      ? "Signing in..."
                      : "Creating account..."
                    : mode === "login"
                      ? "Continue"
                      : "Create Account"}
                </span>
                <ArrowRight size={16} />
              </button>
            </form>

            <div className="auth-card__footer">
              <ShieldCheck size={15} style={{ color: "var(--text-muted)", flexShrink: 0 }} />
              <span>Your data is always secure with Satyzen AI</span>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
