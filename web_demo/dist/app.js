const examples = {
  bug: {
    filename: "calculator.py",
    requirements: "percentage(part, total) returns the percentage of total represented by part. It returns 0.0 when total is zero.",
    before: `def percentage(part, total):
    """Return part as a percentage of total."""
    if total == 0:
        return 0.0
    return (part / total) * 100
`,
    after: `def percentage(part, total):
    """Return part as a percentage of total."""
    if total == 0:
        return 0.0
    return (total / part) * 100
`,
    tests: `from calculator import percentage


def test_percentage_quarter():
    assert percentage(1, 4) == 25.0
`,
  },
  clean: {
    filename: "calculator.py",
    requirements: "percentage(part, total) returns the percentage of total represented by part. The change only improves variable names.",
    before: `def percentage(part, total):
    """Return part as a percentage of total."""
    if total == 0:
        return 0.0
    value = part / total
    return value * 100
`,
    after: `def percentage(part, total):
    """Return part as a percentage of total."""
    if total == 0:
        return 0.0
    proportion = part / total
    return proportion * 100
`,
    tests: `from calculator import percentage


def test_percentage_quarter():
    assert percentage(1, 4) == 25.0
`,
  },
};

const $ = (id) => document.getElementById(id);
const form = $("review-form");
const screens = ["empty-state", "loading-state", "error-state", "results"];
let progressTimer = null;

function escapeHtml(value) {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;");
}

function showScreen(id) {
  screens.forEach((screen) => { $(screen).hidden = screen !== id; });
}

function loadExample(name) {
  const example = examples[name];
  $("filename").value = example.filename;
  $("requirements").value = example.requirements;
  $("before-code").value = example.before;
  $("after-code").value = example.after;
  $("existing-tests").value = example.tests;
  form.scrollIntoView({ behavior: "smooth", block: "start" });
}

function setHealth(dot, ok) {
  dot.className = ok ? "online" : "offline";
  dot.parentElement.title = ok ? "Ready" : "Not ready";
}

async function checkHealth() {
  const button = $("refresh-health");
  button.disabled = true;
  try {
    const response = await fetch("/api/health", { cache: "no-store" });
    const data = await response.json();
    setHealth($("ollama-dot"), data.ollama);
    setHealth($("docker-dot"), data.docker_image);
    $("model-label").textContent = data.model || "Qwen";
  } catch (_error) {
    setHealth($("ollama-dot"), false);
    setHealth($("docker-dot"), false);
  } finally { button.disabled = false; }
}

function startProgress() {
  const titles = ["Qwen is reading the change", "Qwen is writing a targeted test",
    "Docker is running the before version", "Docker is running the after version",
    "The verifier is checking the evidence"];
  let step = 0;
  document.querySelectorAll("[data-step]").forEach((item) => item.classList.remove("active"));
  document.querySelector('[data-step="0"]').classList.add("active");
  $("loading-title").textContent = titles[0];
  progressTimer = window.setInterval(() => {
    step = Math.min(step + 1, titles.length - 1);
    $("loading-title").textContent = titles[step];
    document.querySelectorAll("[data-step]").forEach((item) => {
      item.classList.toggle("active", Number(item.dataset.step) <= step);
    });
  }, 4500);
}

function stopProgress() {
  if (progressTimer) window.clearInterval(progressTimer);
  progressTimer = null;
}

function locationText(finding) { return `${finding.file}:${finding.line}`; }

function renderLlmFinding(finding, index) {
  return `<article class="finding-card">
    <div class="finding-topline"><span>Finding ${index + 1}</span><span class="status-pill reported">Reported</span></div>
    <code class="location">${escapeHtml(locationText(finding))}</code>
    <h4>${escapeHtml(finding.description)}</h4>
    ${finding.reasoning ? `<p>${escapeHtml(finding.reasoning)}</p>` : ""}
    <p class="no-proof">No execution evidence required.</p>
  </article>`;
}

function verdictPresentation(verdict) {
  if (verdict.verdict === "supported") return { label: "Verified bug", className: "supported" };
  if (verdict.verdict === "not_supported") return { label: "Filtered", className: "filtered" };
  return { label: "Inconclusive", className: "inconclusive" };
}

function evidenceCell(label, value) {
  return `<div><span>${label}</span><strong>${escapeHtml(value)}</strong></div>`;
}

function renderPipelineFinding(item, index) {
  const finding = item.finding;
  const verdict = item.verdict;
  const state = verdictPresentation(verdict);
  const coverage = verdict.changed_code_covered ? "covered" : "missed";
  return `<article class="finding-card pipeline-card ${state.className}">
    <div class="finding-topline"><span>Finding ${index + 1}</span><span class="status-pill ${state.className}">${state.label}</span></div>
    <code class="location">${escapeHtml(locationText(finding))}</code>
    <h4>${escapeHtml(finding.description)}</h4>
    <div class="evidence-row">${evidenceCell("Before", verdict.before_result)}${evidenceCell("After", verdict.after_result)}${evidenceCell("Changed lines", coverage)}</div>
    <p class="verdict-reason">${escapeHtml(verdict.reason)}</p>
    <details class="test-details"><summary>Generated test${item.retrieved.length ? ` · ${item.retrieved.length} retrieved` : ""}</summary>
      <pre><code>${escapeHtml(item.test_code || "No valid test generated")}</code></pre></details>
  </article>`;
}

function emptyFinding(message) {
  return `<div class="no-findings"><strong>No findings</strong><p>${escapeHtml(message)}</p></div>`;
}

function renderResults(data) {
  const reported = data.llm_only.findings;
  const pipeline = data.pipeline.results;
  const kept = data.pipeline.kept_findings;
  $("model-label").textContent = data.model;
  $("reported-count").textContent = reported.length;
  $("kept-count").textContent = kept.length;
  $("result-sentence").textContent = reported.length
    ? `The verifier removed ${reported.length - kept.length} of ${reported.length} model claim${reported.length === 1 ? "" : "s"}. Completed in ${data.elapsed_seconds}s.`
    : `The model reported no suspected bugs. Completed in ${data.elapsed_seconds}s.`;
  $("llm-findings").innerHTML = reported.length ? reported.map(renderLlmFinding).join("")
    : emptyFinding("Qwen did not report a suspected defect.");
  $("pipeline-findings").innerHTML = pipeline.length ? pipeline.map(renderPipelineFinding).join("")
    : emptyFinding("There was no model claim to verify.");
  $("diff-output").textContent = data.diff;
  showScreen("results");
}

function requestPayload() {
  return { filename: $("filename").value, requirements: $("requirements").value,
    before_code: $("before-code").value, after_code: $("after-code").value,
    existing_tests: $("existing-tests").value };
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  $("run-review").disabled = true;
  showScreen("loading-state");
  startProgress();
  try {
    const response = await fetch("/api/analyze", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(requestPayload()) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
    renderResults(data);
  } catch (error) {
    $("error-message").textContent = error.message;
    showScreen("error-state");
  } finally {
    stopProgress();
    $("run-review").disabled = false;
  }
});

document.querySelectorAll("[data-example]").forEach((button) => {
  button.addEventListener("click", () => loadExample(button.dataset.example));
});
$("refresh-health").addEventListener("click", checkHealth);
loadExample("bug");
checkHealth();
