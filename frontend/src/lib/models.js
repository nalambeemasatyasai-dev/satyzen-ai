import { apiRequest } from "./api.js";

export async function fetchModelsCatalog(refresh = false) {
  const qs = refresh ? "?refresh=true" : "";
  return apiRequest(`/models${qs}`);
}

export function pickInitialModel(preferred, catalog) {
  const list = catalog?.models || [];
  if (preferred && list.some((m) => m.id === preferred)) {
    return preferred;
  }
  if (catalog?.default_model && list.some((m) => m.id === catalog.default_model)) {
    return catalog.default_model;
  }
  return list[0]?.id || "";
}

export function formatModelOptionLabel(m) {
  const tags = [];
  if (m.is_default) tags.push("Default");
  if (!m.supports_tools) tags.push("Chat only");
  return tags.length > 0 ? `${m.label} (${tags.join(", ")})` : m.label;
}
