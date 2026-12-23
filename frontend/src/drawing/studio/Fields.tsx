import { useEffect, useState, type ReactNode } from "react";

const show = (value: number | null | undefined) => value == null ? "" : String(value).replace(".", ",");

/** 1.250 có thể là một nghìn hai trăm rưỡi hoặc 1,25, nên hỏi lại thay vì đoán. */
const unclear = (raw: string) => /^-?[1-9]\d{0,2}(\.\d{3})+$/.test(raw.trim());

/** Ô số có nút cộng trừ cỡ ngón tay. Gõ dở thì chưa gửi đi. `min` là số nhỏ nhất nút trừ xuống được; `signed` cho số âm. */
export function Num({ label, unit = "m", value, step = .1, digits = 3, min, signed = false, onChange }: {
  label: string; unit?: string; value: number | null | undefined; step?: number; digits?: number; min?: number; signed?: boolean;
  onChange: (value: number) => void;
}) {
  const [text, setText] = useState(show(value));
  useEffect(() => { setText(old => value != null && Number(old.replace(",", ".")) === value ? old : show(value)); }, [value]);
  const put = (raw: string) => {
    setText(raw);
    const n = Number(raw.replace(",", "."));
    if (raw.trim() && !unclear(raw) && Number.isFinite(n) && n !== value) onChange(n);
  };
  const nudge = (way: number) => {
    const next = Number(((value ?? 0) + way * step).toFixed(digits));
    if (!signed && (min === undefined ? next <= 0 : next < min)) return;
    put(String(next));
  };
  return <div className="studio-num">
    <span aria-hidden="true">{label}</span>
    <div>
      <button type="button" aria-label={"Giảm: " + label} onClick={() => nudge(-1)}>−</button>
      <input inputMode={signed ? "text" : "decimal"} aria-label={label + (unit ? ` (${unit})` : "")} value={text} onChange={e => put(e.target.value)}
        onBlur={() => setText(show(value))}/>
      <em aria-hidden="true">{unit}</em>
      <button type="button" aria-label={"Tăng: " + label} onClick={() => nudge(1)}>+</button>
    </div>
    {unclear(text) && <p role="alert">Gõ {text.replace(/\./g, "")} hoặc {text.replace(".", ",")} để rõ là số nào.</p>}
  </div>;
}

export function Check({ label, value, onChange }: { label: string; value: boolean; onChange: (value: boolean) => void }) {
  return <label className="studio-check"><input type="checkbox" checked={value} onChange={e => onChange(e.target.checked)}/> {label}</label>;
}

export function Choice<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: readonly (readonly [T, string])[]; onChange: (value: T) => void;
}) {
  return <div className="studio-choice" role="group" aria-label={label}>
    {options.map(([key, text]) => <button key={key} type="button" aria-pressed={value === key} onClick={() => onChange(key)}>{text}</button>)}
  </div>;
}

export function Group({ title, children, open = true }: { title: string; children: ReactNode; open?: boolean }) {
  return <details className="studio-group" open={open}><summary>{title}</summary>{children}</details>;
}
