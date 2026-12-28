import { useId, useRef } from "react";
import { displayDateTime, parseDateTime } from "../lib/validity";

type Props = {
  label: string;
  value: string;
  onChange: (value: string) => void;
};

export function ValidityInput({ label, value, onChange }: Props) {
  const id = useId();
  const picker = useRef<HTMLInputElement>(null);
  const iso = parseDateTime(value);
  return (
    <div className="validity-input">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        placeholder="DD.MM.YYYY HH:mm"
        autoComplete="off"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onBlur={() => { if (iso) onChange(displayDateTime(iso)); }}
        required
      />
      <button
        type="button"
        aria-label={`Choose ${label}`}
        onClick={() => {
          const input = picker.current!;
          if (input.showPicker) input.showPicker();
          else input.click();
        }}
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <rect x="3" y="5" width="18" height="16" rx="2" />
          <path d="M7 2v6m10-6v6M3 11h18" />
        </svg>
      </button>
      <input
        ref={picker}
        type="datetime-local"
        tabIndex={-1}
        aria-hidden="true"
        value={iso}
        onChange={(event) => onChange(displayDateTime(event.target.value))}
      />
    </div>
  );
}
