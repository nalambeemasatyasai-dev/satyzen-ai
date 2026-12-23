import React from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";

/**
 * Prevents unexpected child render exceptions from unmounting the entire workspace
 * into a blank page, offering quick recovery without losing navigation state.
 */
export class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, errorMessage: "" };
  }

  static getDerivedStateFromError(error) {
    return {
      hasError: true,
      errorMessage: error instanceof Error ? error.message : String(error || "Unexpected rendering error"),
    };
  }

  componentDidCatch(error, info) {
    console.error("[Satyzen ErrorBoundary]", error, info);
  }

  handleReset = () => {
    this.setState({ hasError: false, errorMessage: "" });
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div className="page-scroll">
        <div className="page-container page-container--narrow" style={{ paddingTop: "40px" }}>
          <div className="card" style={{ padding: "24px", display: "flex", flexDirection: "column", gap: "14px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "10px", color: "var(--danger)" }}>
              <AlertTriangle size={20} />
              <h2 style={{ margin: 0, fontSize: "1.05rem" }}>Something went wrong displaying this view</h2>
            </div>
            <p style={{ margin: 0, color: "var(--text-secondary)", fontSize: "0.9rem" }}>
              {this.state.errorMessage || "An unexpected UI error occurred."}
            </p>
            <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
              <button type="button" className="btn btn-primary btn-sm" onClick={this.handleReset}>
                <RotateCcw size={14} />
                <span>Try Again</span>
              </button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => window.location.reload()}>
                Reload App
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }
}
