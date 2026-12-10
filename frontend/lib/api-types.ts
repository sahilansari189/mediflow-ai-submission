export type Facility = {
  id: number;
  name: string;
  facility_type: string;
  address: string;
  latitude: number;
  longitude: number;
  risk_level: string;
  surplus: number;
  at_risk: number;
};

export type TransferRoute = {
  source_facility_id: number;
  destination_facility_id: number;
};

type TransferSummary = {
  id: number;
  quantity: number;
  evidence: { medicine: string; source: string; destination: string };
};

export type TransferDetail = TransferSummary & TransferRoute & {
  status: string;
  explanation: string;
  estimated_delivery_time: number;
  estimated_cost: number;
  evidence: {
    distance_km: number;
    expiry_date: string;
    shortage_reduction: number;
    wastage_prevented: number;
    donor_before: number;
    donor_after: number;
    donor_protected: number;
    recipient_before: number;
    recipient_after: number;
    priority: number;
    constraints: Record<string, boolean>;
    priority_factors: Record<string, number>;
    before_timeline: InventoryPoint[];
    after_timeline: InventoryPoint[];
  };
};

export type NetworkGraph = { facilities: Facility[]; proposals: TransferRoute[] };
export type CountBucket = { name: string; value: number };
export type InventoryPoint = { date: string; inventory: number };
export type DemandPoint = {
  date: string;
  historical?: number;
  forecast?: number;
  lower_bound?: number | null;
  upper_bound?: number | null;
};

type StockoutSummary = {
  id: number;
  risk_level: string;
  predicted_stockout_date: string | null;
  estimated_shortage: number;
  evidence: { facility: string; medicine: string };
};

export type StockoutDetail = StockoutSummary & {
  days_remaining: number | null;
  evidence: {
    usable: number;
    safety_stock: number;
    intervention: string;
    projected_inventory: (InventoryPoint & { shortage: number })[];
  };
};

export type ConsumptionRecord = {
  consumption_date: string;
  quantity_consumed: number;
  demand_quantity: number;
};

export type ForecastSeries = {
  items: {
    forecast_date: string;
    predicted_demand: number;
    lower_bound: number | null;
    upper_bound: number | null;
  }[];
  history: ConsumptionRecord[];
  interval_basis: string;
};

export type Overview = {
  date: string;
  kpis: {
    facilities: number;
    skus: number;
    facilities_at_risk: number;
    predicted_stockouts: number;
    expiry_units: number;
    surplus_units: number;
    pending_proposals: number;
    avoidable_wastage: number;
    procurement: number;
  };
  health: number | null;
  health_formula: string;
  distribution: CountBucket[];
  facilities: Facility[];
  demand: DemandPoint[];
  inventory: InventoryPoint[];
  expiry_timeline: CountBucket[];
  priority: StockoutSummary[];
  recommendations: TransferSummary[];
};

export type SimulationControls = {
  demand_increase: number;
  supplier_delay: number;
  transport_cost_percent: number;
  budget_percent: number;
  inventory_percent: number;
  duration: number;
  capacity_percent: number;
  safety_days: number;
};

export type SimulationPreset = {
  id: string;
  name: string;
  defaults: Partial<SimulationControls> & {
    facility_unavailable?: boolean;
    near_expiry?: boolean;
    cold_chain_failure?: boolean;
  };
};

export type SimulationSummary = { id: number; scenario_name: string; created_at: string };

export type SimulationMetrics = {
  projected_stockouts: number;
  stockout_days: number;
  demand_fulfillment: number;
  expiry_wastage: number;
  procurement_expenditure: number;
  transportation_expenditure: number;
  emergency_procurement_units: number;
  inventory_utilization: number;
};

type SimulationOutcome = SimulationMetrics & {
  timeline: InventoryPoint[];
  facility_timelines: { id: number; name: string; inventory: number[] }[];
};

export type SimulationResult = SimulationSummary & {
  scenario_parameters: { duration: number };
  baseline_results: SimulationOutcome;
  optimized_results: SimulationOutcome & {
    wastage_value_avoided: number;
    procurement_savings_vs_purchase_only: number;
  };
};
