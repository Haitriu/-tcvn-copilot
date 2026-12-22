// Phần phản hồi của POST /traffic/estimate mà trang này dùng (backend/app/traffic/estimate.py).
export interface MoveResult { connection: string; flow_veh_h: number; capacity_veh_h: number; vc: number; delay_s: number; method: string }
export interface JunctionResult {
  id: string; cycle_s: number; cycle_method: string; lost_time_s: number; sum_critical_y: number; average_delay_s: number; max_vc: number;
  phases: { id: string; connections: string[]; critical_y: number; critical_connection: string | null; green_s: number }[]; movements: MoveResult[];
}
export interface LinkResult { id: string; kind: "edge" | "bridge"; flow_veh_h: number; capacity_veh_h: number; vc: number; free_flow_time_s: number; travel_time_s: number }
export interface Scenario {
  name: string; junctions: JunctionResult[]; links: LinkResult[]; modifications: string[]; warnings: string[];
  assignment: { method: string; note: string; iterations?: number; relative_gap?: number; converged?: boolean; assignment_converged?: boolean; signals_stable?: boolean; signal_iterations?: number };
  totals: {
    trips_veh: number; total_travel_time_veh_h: number; total_delay_veh_h: number; average_travel_time_s: number; average_delay_s: number;
    max_vc_link: number | null; max_vc_link_id: string | null; max_vc_junction: number | null; max_vc_junction_id: string | null;
  };
}
export interface Estimate {
  label: string; calibrated: boolean; network_revision: string; scenarios: { existing: Scenario; project: Scenario };
  warnings: string[]; method_notes: string[]; demand: { analysis_period_h: number; notes: string[] };
}
