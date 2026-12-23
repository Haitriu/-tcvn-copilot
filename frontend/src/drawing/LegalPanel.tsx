import { useEffect, useState } from "react";
import { request } from "../api";
import { DossierPanel } from "./DossierPanel";

type Status = "in_force" | "partially_amended" | "expired" | "not_yet_effective" | "unknown" | "not_found";
interface Reference {
  key: string; raw: string; places: string[]; place_count: number; status: Status;
  severity: "ok" | "warning" | "error"; message: string; current_key: string | null;
}
export interface LegalCheck {
  at_date: string; source: string | null; text_items: number; cited: Reference[]; rule_basis: Reference[];
  conclusion: "no_basis" | "needs_review" | "issues"; message: string; not_checked: string[];
}

const statusLabel: Record<Status, string> = {
  in_force: "Còn hiệu lực", partially_amended: "Đã sửa đổi", expired: "Hết hiệu lực",
  not_yet_effective: "Chưa có hiệu lực", unknown: "Chưa rõ", not_found: "Chưa tra được",
};
const badge = { ok: "ok", warning: "warning", error: "error" };

function Table({ caption, items }: { caption: string; items: Reference[] }) {
  return <div className="clearance-table"><table>
    <caption>{caption}</caption>
    <thead><tr><th scope="col">Văn bản</th><th scope="col">Hiệu lực</th><th scope="col">Nơi nhắc đến</th></tr></thead>
    <tbody>{items.map(r => <tr key={r.key} data-status={r.status}>
      <th scope="row">{r.key}</th>
      <td><span className={"badge " + badge[r.severity]}>{statusLabel[r.status]}</span><small>{r.message}</small></td>
      <td>{r.places.join("; ")}{r.place_count > r.places.length && ` và ${r.place_count - r.places.length} nơi khác`}</td>
    </tr>)}</tbody>
  </table></div>;
}

export function LegalPanel({ id, active, version }: { id: string; active: boolean; version: unknown }) {
  const today = new Date();
  const [at, setAt] = useState(() => new Date(today.getTime() - today.getTimezoneOffset() * 60_000).toISOString().slice(0, 10));
  const [check, setCheck] = useState<LegalCheck>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!active || !at) return;
    const controller = new AbortController();
    setError("");
    request<LegalCheck>(`/drawing/projects/${encodeURIComponent(id)}/legal?at=${at}`, { signal: controller.signal })
      .then(setCheck)
      .catch((e: Error) => { if (!controller.signal.aborted) { setCheck(undefined); setError(e.message); } });
    return () => controller.abort();
  }, [id, active, at, version]);

  return <div className="legal-panel" data-testid="legal-panel">
    <label>Xét tại ngày <input type="date" value={at} onChange={e => setAt(e.target.value)}/></label>
    <DossierPanel id={id} active={active} at={at}/>
    <h3>Hiệu lực văn bản viện dẫn</h3>
    {error && <p className="msg bad" role="alert">{error}</p>}
    {!check && !error && <p role="status">Đang tra hiệu lực…</p>}
    {check && <>
      <p className={"msg " + (check.conclusion === "issues" ? "bad" : "warning")} data-testid="legal-conclusion">{check.message}</p>
      {check.source
        ? check.cited.length
          ? <Table caption={`Ghi trong bản vẽ ${check.source}`} items={check.cited}/>
          : <p>Không thấy số hiệu tiêu chuẩn hay văn bản nào trong {check.source}.</p>
        : <p>Dự án chưa có tệp bản vẽ chứa chữ, nên chưa có văn bản viện dẫn để kiểm.</p>}
      {check.rule_basis.length > 0 && <Table caption="Bộ luật của hệ thống đang dựa vào" items={check.rule_basis}/>}
      <p className="muted">Dữ liệu hiệu lực lấy từ thẻ <strong>Hiệu lực</strong> ở đầu trang. Nạp thêm văn bản tại đó để tra được nhiều hơn.</p>
      <h3>Phần pháp lý chưa kiểm</h3>
      <ul>{check.not_checked.map(n => <li key={n}>{n}</li>)}</ul>
    </>}
  </div>;
}
