import { useEffect, useState } from "react";
import { listRecentProjects, type RecentProject, type RecentProjectPage, type RunStatus } from "./api";

const statuses: Record<RunStatus, string> = {
  queued: "Đang chờ", running: "Đang xử lý", succeeded: "Có kết quả",
  failed: "Lần chạy cuối thất bại", cancelled: "Lần chạy cuối đã hủy", unknown: "Chưa rõ trạng thái",
};

export function RecentProjects({ userId, disabled, onOpen }: {
  userId: number; disabled: boolean; onOpen: (project: RecentProject) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [retry, setRetry] = useState(0);
  const [page, setPage] = useState<RecentProjectPage>();
  const [items, setItems] = useState<RecentProject[]>([]);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(false);
    void listRecentProjects(offset, controller.signal).then(data => {
      if (controller.signal.aborted) return;
      const own = data.items.filter(project => project.owner_id === userId);
      setItems(previous => offset === 0 ? own : [
        ...previous, ...own.filter(project => !previous.some(item => item.id === project.id)),
      ]);
      setPage(data);
    }).catch(() => {
      if (!controller.signal.aborted) setError(true);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [offset, retry, userId]);

  const next = page ? page.offset + page.limit : 0;
  return <section className="card" aria-labelledby="recent-projects-title" aria-busy={loading}>
    <h2 id="recent-projects-title">Dự án gần đây</h2>
    {items.length > 0 && <ul className="recent-projects">
      {items.map(project => <li key={project.id}>
        <strong>{project.name}</strong>
        <span className="muted">{project.last_run_status ? statuses[project.last_run_status] : "Chưa chạy"}</span>
        {project.last_run_status === "succeeded" && <button className="s" type="button"
          disabled={disabled} onClick={() => onOpen(project)}>Mở kết quả</button>}
      </li>)}
    </ul>}
    {loading && <p role="status">Đang tải dự án gần đây…</p>}
    {error && <div>
      <p role="alert">Không tải được danh sách dự án. Bạn vẫn có thể tạo dự án mới.</p>
      <button className="s" type="button" disabled={disabled} onClick={() => setRetry(v => v + 1)}>Thử lại</button>
    </div>}
    {!loading && !error && items.length === 0 && <p className="muted">Chưa có dự án của bạn trên các trang đã tải.</p>}
    {!loading && !error && page && next < page.total && <button className="s" type="button"
      disabled={disabled} onClick={() => setOffset(next)}>Xem thêm</button>}
  </section>;
}
