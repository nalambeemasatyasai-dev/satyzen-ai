import React, { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, Cpu, RefreshCw } from "lucide-react";
import "./ModelSelector.css";

export function ModelSelector({
  models = [],
  selectedModel,
  onSelect,
  onRefresh,
  loading = false,
  error = null,
  fullWidth = false,
  showRefreshButton = true,
  alignLeft = false,
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    const handleEsc = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    window.addEventListener("keydown", handleEsc);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("keydown", handleEsc);
    };
  }, [open]);

  const active = models.find((m) => m.id === selectedModel);
  const triggerText = loading
    ? "Loading Groq models..."
    : active
      ? active.label
      : models.length > 0
        ? "Select model"
        : error
          ? "Models unavailable"
          : "No active models";

  return (
    <div className="model-sel" ref={rootRef}>
      <div className="model-sel__row">
        <button
          type="button"
          disabled={loading || models.length === 0}
          onClick={() => setOpen((o) => !o)}
          title={error || "Select active GroqCloud model"}
          aria-expanded={open}
          aria-haspopup="listbox"
          className={`model-sel__trigger ${fullWidth ? "model-sel__trigger--full" : ""}`}
        >
          <span style={{ display: "inline-flex", alignItems: "center", gap: "7px", minWidth: 0 }}>
            <Cpu size={14} style={{ color: "var(--brand)", flexShrink: 0 }} />
            <span className="model-sel__label">{triggerText}</span>
          </span>
          <ChevronDown
            size={14}
            style={{
              color: "var(--text-muted)",
              flexShrink: 0,
              transform: open ? "rotate(180deg)" : "none",
              transition: "transform 140ms ease",
            }}
          />
        </button>

        {showRefreshButton && onRefresh && (
          <button
            type="button"
            disabled={loading}
            onClick={onRefresh}
            className="btn btn-secondary btn-sm"
            title="Refresh available models from GroqCloud"
          >
            <RefreshCw size={13} className={loading ? "spin" : ""} />
            <span>Refresh</span>
          </button>
        )}
      </div>

      {open && (
        <div
          className={`model-sel__menu ${alignLeft ? "model-sel__menu--left" : ""}`}
          role="listbox"
          aria-label="Available GroqCloud models"
        >
          <div className="model-sel__menu-header">
            <span>GroqCloud Live Models ({models.length})</span>
            {onRefresh && (
              <button
                type="button"
                disabled={loading}
                onClick={() => onRefresh()}
                className="btn-icon"
                style={{ width: "22px", height: "22px" }}
                title="Refresh model catalog"
              >
                <RefreshCw size={12} className={loading ? "spin" : ""} />
              </button>
            )}
          </div>

          <div className="model-sel__list">
            {models.map((m) => {
              const isSelected = m.id === selectedModel;
              return (
                <button
                  key={m.id}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  onClick={() => {
                    onSelect(m.id);
                    setOpen(false);
                  }}
                  className={`model-sel__option ${isSelected ? "model-sel__option--selected" : ""}`}
                >
                  <div style={{ minWidth: 0 }}>
                    <div className="model-sel__option-name">{m.label}</div>
                    <div className="model-sel__option-id">{m.id}</div>
                    <div className="model-sel__caps">
                      {m.is_default && (
                        <span className="model-sel__cap-pill model-sel__cap-pill--default">Default</span>
                      )}
                      {m.supports_tools ? (
                        <span className="model-sel__cap-pill">Tools</span>
                      ) : (
                        <span className="model-sel__cap-pill">Chat only</span>
                      )}
                      {m.supports_json_mode && <span className="model-sel__cap-pill">JSON</span>}
                      {m.context_window && (
                        <span className="model-sel__cap-pill">
                          {Math.round(m.context_window / 1000)}k ctx
                        </span>
                      )}
                    </div>
                  </div>
                  {isSelected && (
                    <Check size={15} style={{ color: "var(--brand)", flexShrink: 0, marginTop: "2px" }} />
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
