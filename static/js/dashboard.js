const BLUE = "#2a78d6", AQUA = "#1baf7a";
const charts = {};
Chart.defaults.font.family = '"Segoe UI", system-ui, Arial, sans-serif';
Chart.defaults.color = "#5c6a7a";
Chart.defaults.maintainAspectRatio = false;
Chart.defaults.animation = false;

const show = (v, suffix = "") => (v === null || v === undefined ? "-" : v + suffix);
const KPIS = [
  ["customers", "Registered customers"], ["tickets", "Support tickets"], ["open", "Open tickets"],
  ["resolved", "Resolved / closed"], ["pending_complaints", "Pending complaints"],
  ["escalated_complaints", "Escalated complaints (ever)"], ["avg_response_h", "Avg first response", " h"],
  ["avg_resolution_h", "Avg resolution", " h"], ["sla_response", "First response SLA", "%"],
  ["sla_resolution", "Resolution SLA", "%"], ["csat", "CSAT (ratings 4-5)", "%"], ["avg_rating", "Average rating", " / 5"],
  ["nps", "Net Promoter Score"], ["followup_rate", "Follow-up completion", "%"],
];

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function table(id, head, rows) {
  const t = document.getElementById(id);
  t.replaceChildren();
  const hr = t.createTHead().insertRow();
  head.forEach((h) => hr.appendChild(el("th", h)));
  const body = t.createTBody();
  rows.forEach((r) => {
    const tr = body.insertRow();
    r.forEach((v) => (tr.insertCell().textContent = show(v)));
  });
}

function draw(id, type, labels, datasets, options = {}) {
  if (charts[id]) charts[id].destroy();
  charts[id] = new Chart(document.getElementById(id), {
    type, data: { labels, datasets },
    options: Object.assign({ interaction: { mode: "index", intersect: false } }, options),
  });
}

function hbar(id, counts, order) {
  const keys = order ? order.filter((k) => k in counts) : Object.keys(counts);
  draw(id, "bar", keys, [{ label: "Tickets", data: keys.map((k) => counts[k]), backgroundColor: BLUE, borderRadius: 4, maxBarThickness: 18 }], {
    indexAxis: "y", plugins: { legend: { display: false } },
    scales: { x: { beginAtZero: true, ticks: { precision: 0 } }, y: { grid: { display: false } } },
  });
}

async function load() {
  const query = new URLSearchParams(new FormData(document.getElementById("filters")));
  const res = await fetch("/api/dashboard?" + query);
  if (!res.ok) return;
  const d = await res.json();

  document.getElementById("kpis").replaceChildren(...KPIS.map(([key, label, unit]) => {
    const box = el("div", undefined, "kpi");
    box.append(el("span", label), el("strong", show(d.kpis[key], unit || "")));
    return box;
  }));

  const months = d.monthly.map((m) => m.month);
  draw("trend", "bar", months, [
    { label: "Complaints", data: d.monthly.map((m) => m.complaints), backgroundColor: BLUE, borderColor: "#fff", borderWidth: 1 },
    { label: "Other tickets", data: d.monthly.map((m) => m.other), backgroundColor: AQUA, borderColor: "#fff", borderWidth: 1 },
  ], { scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, ticks: { precision: 0 } } } });

  const line = (label, key, color, style) => ({ label, data: d.monthly.map((m) => m[key]), borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 4, pointStyle: style });
  draw("quality", "line", months, [line("Resolution SLA %", "sla", BLUE, "circle"), line("CSAT %", "csat", AQUA, "rectRot")],
    { scales: { y: { min: 0, max: 100 } }, plugins: { legend: { labels: { usePointStyle: true } } } });

  table("monthlyTable", ["Month", "Complaints", "Other", "SLA %", "CSAT %", "NPS"],
    d.monthly.map((m) => [m.month, m.complaints, m.other, m.sla, m.csat, m.nps]));
  hbar("status", d.status, ["Open", "In Progress", "Pending", "Escalated", "Resolved", "Closed"]);
  hbar("priority", d.priority, ["Critical", "High", "Medium", "Low"]);
  hbar("category", d.category);

  const c = d.comparison;
  table("comparison", ["Measure (month to date)", c.previous.label, c.current.label],
    ["Tickets", "Complaints", "Resolution SLA %", "CSAT %"].map((k) => [k, c.previous[k], c.current[k]]));

  const cols = ["Associate", "Assigned", "Resolved", "Open", "Avg resolution (h)", "SLA %", "Avg rating", "Follow-up %"];
  table("associates", cols, d.associates.map((a) => cols.map((k) => a[k])));
}

document.getElementById("filters").addEventListener("change", load);
document.getElementById("filters").addEventListener("reset", () => setTimeout(load));
load();
