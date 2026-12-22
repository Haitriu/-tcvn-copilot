import { useEffect, useState } from "react";
import { request } from "../api";
import type { Coverage, Violation } from "./api";
import type { ClearanceFinding } from "./ClearancePanel";
import type { LegalCheck } from "./LegalPanel";

type Tone = "issue" | "review" | "todo" | "clear";
const toneLabel: Record<Tone, string> = {
  issue: "Có phát hiện", review: "Cần kiểm tra", todo: "Chưa làm", clear: "Chưa thấy vấn đề",
};
const toneBadge: Record<Tone, string> = { issue: "error", review: "warning", todo: "queued", clear: "info" };
interface Item<T> { tab: T; title: string; tone: Tone; text: string }

export type SummaryTab = "rules" | "legal" | "clearance" | "variants";

/** Tóm tắt các bước thẩm tra. Không có trạng thái "đạt": hệ thống chỉ nói đã thấy gì và chưa kiểm gì. */
export function ReviewSummary({ id, violations, coverage, bridgePlaced, findings, applied, version, onOpen }: {
  id: string; violations: Violation[]; coverage: Coverage | null; bridgePlaced: boolean;
  findings: ClearanceFinding[]; applied: boolean; version: unknown; onOpen: (tab: SummaryTab) => void;
}) {
  const [legal, setLegal] = useState<LegalCheck | null>();
  useEffect(() => {
    const controller = new AbortController();
    setLegal(undefined);
    request<LegalCheck>(`/drawing/projects/${encodeURIComponent(id)}/legal`, { signal: controller.signal })
      .then(setLegal).catch(() => { if (!controller.signal.aborted) setLegal(null); });
    return () => controller.abort();
  }, [id, version]);

  const outcomes = coverage?.outcomes ?? [];
  const evaluated = outcomes.filter(o => o.status === "pass" || o.status === "fail").length;
  const applicable = outcomes.filter(o => o.status !== "not_applicable").length;
  const rules: Item<SummaryTab> = {
    tab: "rules", title: "Tiêu chuẩn thiết kế",
    tone: violations.length ? "issue" : evaluated ? "clear" : "review",
    text: evaluated ? `${violations.length} phát hiện. Đã kiểm ${evaluated}/${applicable} luật áp dụng.` : "Chưa kiểm được luật nào cho loại đường này.",
  };
  const law: Item<SummaryTab> = {
    tab: "legal", title: "Pháp lý",
    tone: legal?.conclusion === "issues" ? "issue" : "review",
    text: legal === undefined ? "Đang tra hiệu lực văn bản…" : legal?.message ?? "Chưa tra được hiệu lực văn bản.",
  };
  const hits = findings.filter(f => f.geometric_result === "intersects").length;
  const unsure = findings.filter(f => f.geometric_result === "insufficient_data").length;
  const low = findings.filter(f => f.below_required && f.geometric_result !== "intersects").length;
  const clash: Item<SummaryTab> = {
    tab: "clearance", title: "Giao cắt với hiện trạng",
    tone: hits || low ? "issue" : unsure ? "review" : findings.length ? "clear" : "todo",
    text: findings.length ? `${hits} chỗ giao nhau, ${low ? low + " chỗ hở thấp hơn yêu cầu đã nhập, " : ""}${unsure} chỗ thiếu dữ liệu, trong ${findings.length} kết quả.`
      : bridgePlaced ? "Đã đặt cầu. Khai báo vật cản rồi bấm kiểm." : "Cần đặt cầu lên bản đồ trước.",
  };
  const better: Item<SummaryTab> = {
    tab: "variants", title: "Phương án tốt hơn", tone: applied ? "review" : "todo",
    text: applied ? "Đang xem phương án do hệ thống đề xuất. Cần kỹ sư duyệt."
      : violations.length ? "Có thể tìm phương án giảm vi phạm."
      : evaluated ? "Các luật đã kiểm không báo vi phạm, nên chưa có gì để giảm." : "Chưa kiểm được luật nào, nên chưa có gì để tối ưu.",
  };
  return <section className="review-summary" aria-label="Tóm tắt thẩm tra sơ bộ" data-testid="review-summary">
    {[rules, law, clash, better].map(item => <button key={item.tab} type="button" data-tone={item.tone} onClick={() => onOpen(item.tab)}>
      <span className="review-head"><strong>{item.title}</strong> <span className={"badge " + toneBadge[item.tone]}>{toneLabel[item.tone]}</span></span>
      <span>{item.text}</span>
    </button>)}
  </section>;
}
