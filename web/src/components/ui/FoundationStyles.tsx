import { useEffect } from 'react';

const STYLE_ID = 'bionodulo-ui-foundation-styles';

const FOUNDATION_CSS = `
.bn-ui-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 30px;
  padding: 6px 12px;
  border: 1px solid var(--border-2);
  border-radius: 6px;
  background: var(--surface);
  color: var(--text);
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.bn-ui-button:hover { background: var(--surface-2); }
.bn-ui-button-primary {
  background: var(--accent);
  border-color: var(--accent-dark);
  color: #fff;
}
.bn-ui-button-primary:hover { background: var(--accent-dark); }
.bn-ui-button-danger {
  background: var(--danger);
  border-color: var(--danger);
  color: #fff;
}
.bn-ui-button-ghost {
  background: transparent;
  border-color: transparent;
  color: var(--muted);
}
.bn-ui-button-ghost:hover {
  background: var(--surface-2);
  color: var(--text);
}
.bn-ui-tooltip-trigger {
  display: inline-flex;
}
.bn-ui-tooltip {
  position: fixed;
  z-index: var(--z-tooltip);
  max-width: 260px;
  padding: 6px 8px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--text);
  color: var(--surface);
  box-shadow: var(--shadow);
  font-size: 11px;
  line-height: 1.35;
  pointer-events: none;
}
/* The palette is a Dialog without a title row: the search field heads it and
   the list scrolls under it. */
.bn-ui-command > .modal-body {
  display: flex;
  flex-direction: column;
  min-height: 0;
  padding: 0;
  overflow: hidden;
}
.bn-ui-command-frame {
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.bn-ui-command-input-wrap {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
}
.bn-ui-command-input,
.bn-ui-shortcuts-search,
.bn-ui-shortcut-input {
  width: 100%;
  min-width: 0;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--surface-2);
  color: var(--text);
  font: inherit;
  font-size: 13px;
  outline: none;
}
.bn-ui-command-input {
  border: 0;
  background: transparent;
  font-size: 14px;
}
.bn-ui-command-input:focus,
.bn-ui-shortcuts-search:focus,
.bn-ui-shortcut-input:focus {
  border-color: var(--accent);
}
.bn-ui-command-list {
  max-height: min(58vh, 520px);
  overflow: auto;
  padding: 8px;
}
.bn-ui-command-group {
  margin: 8px 0 4px;
  padding: 0 8px;
  color: var(--muted);
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.bn-ui-command-item {
  width: 100%;
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text);
  text-align: left;
  cursor: pointer;
}
.bn-ui-command-item[aria-selected="true"] {
  background: var(--accent-light);
  color: var(--accent-dark);
}
.bn-ui-command-item:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}
.bn-ui-command-label {
  font-size: 13px;
  font-weight: 650;
}
.bn-ui-command-description {
  margin-top: 1px;
  color: var(--muted);
  font-size: 11px;
}
.bn-ui-empty {
  padding: 24px 16px;
  color: var(--muted);
  text-align: center;
  font-size: 12px;
}
.bn-ui-kbd-list {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
}
.bn-ui-shortcuts-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.bn-ui-shortcuts-search {
  padding: 7px 10px;
}
.bn-ui-shortcuts-tools > .bn-ui-button {
  flex: none;
  white-space: nowrap;
}
.bn-ui-shortcut-section {
  margin-top: 14px;
}
.bn-ui-shortcut-section:first-child {
  margin-top: 0;
}
.bn-ui-shortcut-section-title {
  margin-bottom: 6px;
  color: var(--muted);
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.bn-ui-shortcut-row {
  display: grid;
  grid-template-columns: minmax(180px, 1fr) minmax(160px, 220px) auto;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-top: 1px solid var(--border);
}
.bn-ui-shortcut-label {
  font-size: 12px;
  font-weight: 650;
}
.bn-ui-shortcut-scope {
  display: inline-flex;
  align-items: center;
  width: fit-content;
  margin-top: 4px;
  padding: 2px 6px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--muted);
  font-size: 10px;
  font-weight: 700;
}
.bn-ui-shortcut-desc {
  margin-top: 2px;
  color: var(--muted);
  font-size: 11px;
}
.bn-ui-shortcut-input {
  padding: 6px 8px;
  text-align: center;
  cursor: pointer;
}
.bn-ui-shortcut-input[data-recording="true"] {
  border-color: var(--accent);
  color: var(--accent-dark);
}
.bn-ui-shortcut-conflict {
  color: var(--danger);
  font-size: 10px;
  font-weight: 700;
}
@media (max-width: 720px) {
  .bn-ui-shortcut-row {
    grid-template-columns: 1fr;
    gap: 6px;
  }
}
`;

export function ensureFoundationStyles() {
  if (typeof document === 'undefined' || document.getElementById(STYLE_ID)) return;
  const style = document.createElement('style');
  style.id = STYLE_ID;
  style.textContent = FOUNDATION_CSS;
  document.head.appendChild(style);
}

export function useFoundationStyles() {
  useEffect(() => {
    ensureFoundationStyles();
  }, []);
}

export function FoundationStyles() {
  useFoundationStyles();
  return null;
}
