import type { Method, SamplePlan, Sampling } from "./samplingApi";

export const METHODS: { id: Method; label: string; hint: string }[] = [
  { id: "random", label: "Random", hint: "Every record has the same chance." },
  { id: "highest", label: "Highest values", hint: "The records with the highest values in one or more columns." },
  { id: "groups", label: "Spread over groups", hint: "Records from every group, such as every reason or region." },
  { id: "all", label: "All records", hint: "When there are few enough to look at every one." }
];

const count = (n: number) => n.toLocaleString("en-US");

/** The columns a method can work with. */
export function columnsFor(s: Sampling, method: Method): string[] {
  if (method === "highest") return s.columns.filter((c) => c.number && c.distinct > 1).map((c) => c.name);
  return method === "groups" ? s.columns.filter((c) => c.groups.length).map((c) => c.name) : [];
}

export function startPlan(s: Sampling): SamplePlan {
  const last = s.samples[s.samples.length - 1];
  const plan = s.suggestion?.plan ?? (last?.run_id === s.run_id ? last.plan : null);
  return plan ? { ...plan, seed: null } : { method: "random", size: Math.min(25, s.records), columns: [], share: "proportional", seed: null };
}

/** What still stops this plan, or nothing. */
export function planProblem(s: Sampling, plan: SamplePlan): string {
  if (plan.method === "all") return "";
  if (!Number.isInteger(plan.size) || plan.size < 1) return "Enter how many records.";
  if (plan.size > s.records) return `The result has only ${count(s.records)} records.`;
  if (plan.method === "random") return "";
  const usable = columnsFor(s, plan.method);
  if (!plan.columns.length || !plan.columns.every((c) => usable.includes(c))) return "Choose a column.";
  return plan.method === "highest" && plan.size < plan.columns.length ? `Choose at least ${plan.columns.length} records, one for each column.` : "";
}

/** The plan with another column in this place; without one, the place is removed. */
export function withColumn(plan: SamplePlan, index: number, column: string): SamplePlan {
  const columns = [...plan.columns];
  columns.splice(index, 1, ...(column ? [column] : []));
  return { ...plan, columns };
}

const names = (columns: string[]) => columns.map((c) => `“${c}”`).join(" and ");

export function planText(plan: SamplePlan): string {
  const seed = plan.seed === null ? "" : ` Seed ${plan.seed}.`;
  if (plan.method === "all") return "Every record of the result.";
  if (plan.method === "highest") return `The highest values of ${names(plan.columns)}${plan.columns.length > 1 ? ", taken in turn" : ""}. This says nothing about the other records.`;
  if (plan.method === "groups") return `Spread over ${names(plan.columns)}, ${plan.share === "equal" ? "the same number from each group where possible" : "in proportion to the size of each group"}.${seed}`;
  return `Chosen at random.${seed}`;
}
