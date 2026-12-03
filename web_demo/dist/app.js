const state = { data: null, caseIndex: 0, view: "change" };

const byId = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function percent(value) {
  return value === null || value === undefined ? "n/a" : value.toFixed(3);
}

function renderMetrics() {
  const rows = state.data.metrics;
  const maxima = {
    precision: Math.max(...rows.map((row) => row.precision)),
    recall: Math.max(...rows.map((row) => row.recall)),
    f1: Math.max(...rows.map((row) => row.f1)),
  };
  const minima = { clean_fpr: Math.min(...rows.map((row) => row.clean_fpr)) };
  const header = `
    <div class="metric-row header" role="row">
      <span>System</span><span>Precision</span><span>Recall</span><span>F1</span><span>Clean FPR</span>
    </div>`;
  const body = rows
    .map((row) => {
      const cell = (key, best) => `<span class="metric-value ${best ? "best" : ""}">${percent(row[key])}</span>`;
      return `
        <div class="metric-row" role="row">
          <strong>${escapeHtml(row.label)}</strong>
          ${cell("precision", row.precision === maxima.precision)}
          ${cell("recall", row.recall === maxima.recall)}
          ${cell("f1", row.f1 === maxima.f1)}
          ${cell("clean_fpr", row.clean_fpr === minima.clean_fpr)}
        </div>`;
    })
    .join("");
  byId("metrics-table").innerHTML = header + body;
}

function diffHtml(diff) {
  return diff
    .split("\n")
    .map((line) => {
      let className = "diff-line";
      if (line.startsWith("@@")) className += " diff-hunk";
      else if (line.startsWith("+") && !line.startsWith("+++")) className += " diff-add";
      else if (line.startsWith("-") && !line.startsWith("---")) className += " diff-remove";
      else if (line.startsWith("diff ") || line.startsWith("index ") || line.startsWith("---") || line.startsWith("+++")) className += " diff-meta";
      return `<span class="${className}">${escapeHtml(line || " ")}</span>`;
    })
    .join("");
}

function renderCasePicker() {
  byId("case-picker").innerHTML = state.data.cases
    .map(
      (item, index) => `
        <button class="case-tab" type="button" role="tab" data-case-index="${index}"
          aria-selected="${index === state.caseIndex}" aria-controls="case-panel">
          <span>${escapeHtml(item.eyebrow)}</span>
          <strong>${escapeHtml(item.id)} · ${escapeHtml(item.project)}</strong>
        </button>`
    )
    .join("");
  document.querySelectorAll("[data-case-index]").forEach((button) => {
    button.addEventListener("click", () => selectCase(Number(button.dataset.caseIndex)));
  });
}

function resultLabel(value) {
  return value === true ? "Covered" : value === false ? "Missed" : String(value || "n/a");
}

function renderCase() {
  const item = state.data.cases[state.caseIndex];
  const shell = byId("case-panel");
  shell.classList.remove("filtered", "supported", "warning");
  shell.classList.add(item.accent);

  byId("case-eyebrow").textContent = item.eyebrow;
  byId("case-title").textContent = item.title;
  byId("case-meta").textContent = `${item.id} · ${item.project} · Ground truth: ${item.ground_truth}`;
  byId("decision-badge").textContent = item.final_decision;
  byId("claim-location").textContent = `${item.finding.file}:${item.finding.line}`;
  byId("claim-description").textContent = item.finding.description;
  byId("claim-reasoning").textContent = item.finding.reasoning;
  byId("change-project").textContent = item.project;
  byId("diff-code").innerHTML = diffHtml(item.diff);
  byId("test-code").textContent = item.test_code;
  byId("retrieval-count").textContent = `${item.retrieved.length} retrieved examples`;
  byId("retrieval-list").innerHTML = item.retrieved.length
    ? item.retrieved.map((entry) => `<span>${escapeHtml(entry)}</span>`).join("")
    : "<span>No retrieved examples</span>";
  byId("before-result").textContent = resultLabel(item.verdict.before_result);
  byId("after-result").textContent = resultLabel(item.verdict.after_result);
  byId("coverage-result").textContent = resultLabel(item.verdict.changed_code_covered);
  byId("verdict-reason").textContent = item.verdict.reason;
  byId("case-takeaway").textContent = item.takeaway;
  byId("case-position").textContent = `Case ${state.caseIndex + 1} of ${state.data.cases.length}`;

  renderCasePicker();
  selectView("change");
}

function selectCase(index) {
  const length = state.data.cases.length;
  state.caseIndex = (index + length) % length;
  renderCase();
}

function selectView(view) {
  state.view = view;
  document.querySelectorAll("[data-view]").forEach((button) => {
    button.setAttribute("aria-selected", String(button.dataset.view === view));
  });
  document.querySelectorAll("[data-panel]").forEach((panel) => {
    const active = panel.dataset.panel === view;
    panel.hidden = !active;
    panel.classList.toggle("active", active);
  });
}

async function init() {
  state.data = window.NO_PROOF_NO_BUG_DEMO_DATA;
  if (!state.data) {
    const response = await fetch("demo-data.json");
    if (!response.ok) throw new Error(`Unable to load demo data (${response.status})`);
    state.data = await response.json();
  }
  renderMetrics();
  renderCase();

  document.querySelectorAll("[data-view]").forEach((button) => {
    button.addEventListener("click", () => selectView(button.dataset.view));
  });
  byId("previous-case").addEventListener("click", () => selectCase(state.caseIndex - 1));
  byId("next-case").addEventListener("click", () => selectCase(state.caseIndex + 1));
  document.addEventListener("keydown", (event) => {
    if (event.key === "ArrowLeft") selectCase(state.caseIndex - 1);
    if (event.key === "ArrowRight") selectCase(state.caseIndex + 1);
  });
}

init().catch((error) => {
  byId("case-panel").innerHTML = `<p class="claim-card">${escapeHtml(error.message)}. Rebuild the demo data and reload this page.</p>`;
});
