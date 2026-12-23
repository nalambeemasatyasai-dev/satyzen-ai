import { useState } from "react";
import { ArrowUp, Sparkles } from "lucide-react";
import satyzenRobotHero from "../assets/satyzen-robot-hero.jpg";
import { SatyzenLogoMark } from "../components/ui/SatyzenLogoMark.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import "./HomePage.css";

export function HomePage({ onLaunchPrompt }) {
  const { user } = useAuth();
  const [promptInput, setPromptInput] = useState("");
  const firstName = user?.full_name ? user.full_name.trim().split(/\s+/)[0] : "";

  const submitPrompt = () => {
    const text = promptInput.trim();
    if (!text) return;
    setPromptInput("");
    onLaunchPrompt(text);
  };

  const handleQuickSubmit = (e) => {
    e.preventDefault();
    submitPrompt();
  };

  const handleComposerKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submitPrompt();
    }
  };

  return (
    <div className="home-stage">
      {/* Subtle Lunar Atmosphere: Glowing Moon Crescent & Starfield */}
      <div className="home-sky" aria-hidden="true">
        <div className="home-sky__nebula home-sky__nebula--one" />
        <div className="home-sky__nebula home-sky__nebula--two" />
        <div className="home-sky__stars" />
        <div className="home-moon">
          <div className="home-moon__halo" />
          <svg
            className="home-moon__crescent"
            viewBox="0 0 80 80"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
          >
            <defs>
              <linearGradient id="satyzenMoonGrad" x1="12" y1="10" x2="68" y2="70" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stopColor="#F5F3FF" />
                <stop offset="55%" stopColor="#DDD6FE" />
                <stop offset="100%" stopColor="#93C5FD" />
              </linearGradient>
            </defs>
            <path
              d="M47.8 12.2C32.7 13.3 20.8 25.9 20.8 41.3C20.8 57.4 33.9 70.5 50 70.5C57.6 70.5 64.5 67.6 69.7 62.8C65.6 64.3 61.1 65 56.4 64.7C41.8 63.7 30.8 51 31.8 36.4C32.5 26 38.9 17.2 47.8 12.2Z"
              fill="url(#satyzenMoonGrad)"
            />
          </svg>
        </div>
      </div>

      {/* ChatGPT-Style Centered Prompt Workspace */}
      <div className="home-center">
        <div className="home-greeting-head">
          <span className="home-brand-pill">
            <SatyzenLogoMark size={16} />
            <span>Your AI. Your Work. Executed.</span>
          </span>

          <div className="home-mascot-wrap">
            <div className="home-mascot-ring">
              <img
                src={satyzenRobotHero}
                alt="Satyzen AI Assistant"
                className="home-mascot-img"
              />
            </div>
          </div>

          <h1 className="home-title">
            {firstName ? `How can I help you today, ${firstName}?` : "How can I help you today?"}
          </h1>
          <p className="home-subtitle">
            Draft Gmail messages, schedule Google Calendar events, manage tasks, or run verified workflows in plain language.
          </p>
        </div>

        {/* ChatGPT-like Composer Box */}
        <form onSubmit={handleQuickSubmit} className="home-composer">
          <textarea
            rows={2}
            value={promptInput}
            onChange={(e) => setPromptInput(e.target.value)}
            onKeyDown={handleComposerKeyDown}
            placeholder="Message Satyzen AI — draft an email, create a calendar event, or automate a workflow..."
            className="home-composer__textarea"
            aria-label="Prompt Satyzen AI"
          />

          <div className="home-composer__footer">
            <span className="home-composer__hint">
              <Sparkles size={13} />
              <span>Press Enter to send · Shift + Enter for new line</span>
            </span>

            <button
              type="submit"
              disabled={!promptInput.trim()}
              className="home-composer__send"
              title="Send message"
            >
              <span>Ask AI</span>
              <span className="home-composer__send-icon">
                <ArrowUp size={14} strokeWidth={2.4} />
              </span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
