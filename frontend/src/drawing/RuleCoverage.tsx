import type { Coverage, RuleMode } from "./api";

const modeLabel: Record<RuleMode,string> = {
  demo: "Minh họa (gồm luật chưa xác minh)",
  verified: "Chỉ luật đã xác minh",
};
const statusLabel = {
  pass: "Không thấy vi phạm", fail: "Có phát hiện", not_applicable: "Không áp dụng",
  insufficient_data: "Thiếu dữ liệu", error: "Lỗi",
};
const conclusionLabel = {
  no_basis: "Chưa đủ căn cứ kết luận",
  partial: "Kết quả một phần",
  complete: "Đã đánh giá các luật áp dụng trong phạm vi lần chạy",
};

export function RuleModeSelect({value,onChange}:{value:RuleMode;onChange:(mode:RuleMode)=>void}) {
  return <label>Chế độ kiểm tra
    <select value={value} onChange={e=>onChange(e.target.value==="verified"?"verified":"demo")}>
      <option value="demo">{modeLabel.demo}</option>
      <option value="verified">{modeLabel.verified}</option>
    </select>
  </label>;
}

export function RuleCoverage({coverage}:{coverage:Coverage|null}) {
  return <section className="card" data-testid="drawing-coverage" aria-labelledby="rule-coverage-heading">
    <h3 id="rule-coverage-heading">Độ phủ luật của lần chạy</h3>
    {!coverage ? <p role="status">Không có dữ liệu độ phủ cho kết quả này. Chưa đủ căn cứ kết luận.</p> : <>
      <p><strong>{modeLabel[coverage.mode]}</strong> · {conclusionLabel[coverage.conclusion] ?? conclusionLabel.no_basis}</p>
      {coverage.mode==="demo" && <p className="muted">Kết quả minh họa, không dùng để kết luận tuân thủ.</p>}
      {!coverage.outcomes.length ? <p>Không có luật đã được đánh giá trong lần chạy này.</p> :
        <div style={{overflowX:"auto"}}><table>
          <caption>Trạng thái của từng luật</caption>
          <thead><tr><th scope="col">Mã luật</th><th scope="col">Trạng thái</th><th scope="col">Số phát hiện</th><th scope="col">Lý do</th></tr></thead>
          <tbody>{coverage.outcomes.map(outcome=><tr key={outcome.rule_id}>
            <th scope="row">{outcome.rule_id}</th><td>{statusLabel[outcome.status] ?? "Chưa rõ trạng thái"}</td>
            <td>{outcome.findings}</td><td>{outcome.reason || "—"}</td>
          </tr>)}</tbody>
        </table></div>}
    </>}
  </section>;
}
