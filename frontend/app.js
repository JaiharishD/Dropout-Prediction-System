const userBadge = document.getElementById("userBadge");
const supabaseBadge = document.getElementById("supabaseBadge");
const logoutBtn = document.getElementById("logoutBtn");
const navButtons = Array.from(document.querySelectorAll(".nav-btn"));
const pages = {
  "/app/overview": document.getElementById("page-overview"),
  "/app/intake": document.getElementById("page-intake"),
  "/app/students": document.getElementById("page-students"),
  "/app/interventions": document.getElementById("page-interventions"),
  "/app/alerts": document.getElementById("page-alerts"),
  "/app/admin": document.getElementById("page-admin"),
};

const uploadForm = document.getElementById("uploadForm");
const uploadStatus = document.getElementById("uploadStatus");
const intakeProgress = document.getElementById("intakeProgress");
const mentorPreviewBox = document.getElementById("mentorPreviewBox");
const mentorPreviewBody = document.getElementById("mentorPreviewBody");
const studentsTableBody = document.getElementById("studentsTableBody");
const alertsTableBody = document.getElementById("alertsTableBody");
const usersTableBody = document.getElementById("usersTableBody");
const caseStatus = document.getElementById("caseStatus");
const riskDonut = document.getElementById("riskDonut");
const driverStats = document.getElementById("driverStats");
const studentSearch = document.getElementById("studentSearch");
const caseFilter = document.getElementById("caseFilter");
const kpiTotal = document.getElementById("kpiTotal");
const kpiHigh = document.getElementById("kpiHigh");
const kpiMedium = document.getElementById("kpiMedium");
const kpiLow = document.getElementById("kpiLow");
const feeRiskChart = document.getElementById("feeRiskChart");
const attendanceBandChart = document.getElementById("attendanceBandChart");
const mentorLoadChart = document.getElementById("mentorLoadChart");
const priorityQueueList = document.getElementById("priorityQueueList");

const caseListCards = document.getElementById("caseListCards");
const caseDetailBox = document.getElementById("caseDetailBox");
const caseDetailTitle = document.getElementById("caseDetailTitle");
const interventionsGrid = document.getElementById("interventionsGrid");
const interventionListPanel = document.getElementById("interventionListPanel");
const interventionDetailPanel = document.getElementById("interventionDetailPanel");
const caseBackBtn = document.getElementById("caseBackBtn");
const caseSummary = document.getElementById("caseSummary");
const caseNotesBody = document.getElementById("caseNotesBody");
const mentorOpsBox = document.getElementById("mentorOpsBox");
const assignOpsBox = document.getElementById("assignOpsBox");
const mentorActionOpsBox = document.getElementById("mentorActionOpsBox");

const detailMentorSelect = document.getElementById("detailMentorSelect");
const detailAssignBtn = document.getElementById("detailAssignBtn");
const detailStatusSelect = document.getElementById("detailStatusSelect");
const detailStatusBtn = document.getElementById("detailStatusBtn");
const detailNoteInput = document.getElementById("detailNoteInput");
const detailNoteBtn = document.getElementById("detailNoteBtn");
const detailMentorAlertBtn = document.getElementById("detailMentorAlertBtn");
const detailParentAlertBtn = document.getElementById("detailParentAlertBtn");

const addMentorForm = document.getElementById("addMentorForm");
const mentorAdminStatus = document.getElementById("mentorAdminStatus");
const clearStudentsBtn = document.getElementById("clearStudentsBtn");

let user = null;
let mentors = [];
let allStudents = [];
let allCases = [];
let allAlerts = [];
let selectedCase = null;
let caseNotesRequestId = 0;
const statusTimers = new WeakMap();

function setIntakeStep(activeStep, doneSteps = []) {
  if (!intakeProgress) return;
  intakeProgress.classList.remove("hidden");
  intakeProgress.querySelectorAll(".intake-step").forEach((step) => {
    const name = step.dataset.step;
    step.classList.toggle("active", name === activeStep);
    step.classList.toggle("done", doneSteps.includes(name));
  });
}

function resetIntakeProgress() {
  if (!intakeProgress) return;
  intakeProgress.classList.add("hidden");
  intakeProgress.querySelectorAll(".intake-step").forEach((step) => {
    step.classList.remove("active", "done");
  });
}

function showStatus(box, text) {
  if (!box) return;
  const existingTimer = statusTimers.get(box);
  if (existingTimer) clearTimeout(existingTimer);
  box.classList.remove("hidden");
  box.textContent = text;
  const timer = setTimeout(() => {
    box.textContent = "";
    box.classList.add("hidden");
    statusTimers.delete(box);
  }, 10000);
  statusTimers.set(box, timer);
}

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatPhoneForDisplay(phone) {
  const value = String(phone ?? "").trim();
  if (!value) return "Not available";
  const digits = value.replace(/\D/g, "");
  if (digits.length === 10) return `(IN) +91 ${digits}`;
  if (digits.length === 12 && digits.startsWith("91")) return `(IN) +91 ${digits.slice(2)}`;
  if (value.startsWith("+91") && digits.length === 12) return `(IN) +91 ${digits.slice(2)}`;
  return value;
}

async function apiGet(path) {
  const response = await fetch(path);
  return parseApiResponse(response, path);
}

async function apiPost(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload || {}),
  });
  return parseApiResponse(response, path);
}

async function parseApiResponse(response, path) {
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch (error) {
    const isHtml = text.trim().startsWith("<!DOCTYPE html") || text.trim().startsWith("<html");
    const message = isHtml
      ? `Expected JSON from ${path}, but received an HTML page. Please sign in again and retry.`
      : `Expected JSON from ${path}, but received an invalid response with HTTP ${response.status}.`;
    const parseError = new Error(message);
    parseError.status = response.status;
    parseError.body = text.slice(0, 300);
    throw parseError;
  }

  if (!data || typeof data !== "object") {
    const error = new Error(`Expected JSON from ${path}, but received an empty response with HTTP ${response.status}.`);
    error.status = response.status;
    throw error;
  }

  if (!data.success) {
    const error = new Error(data.message || "Request failed.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function activateRoute(route) {
  const normalizedRoute = route.startsWith("/app/interventions/") ? "/app/interventions" : route;
  Object.values(pages).forEach((page) => page.classList.add("hidden"));
  (pages[normalizedRoute] || pages["/app/overview"]).classList.remove("hidden");
  navButtons.forEach((btn) => btn.classList.toggle("active", btn.dataset.route === normalizedRoute));
  if (normalizedRoute === "/app/interventions") {
    renderInterventionRoute(route);
  }
}

function setRoute(route) {
  window.history.pushState({}, "", route);
  activateRoute(route);
}

function applyRoleVisibility() {
  document.querySelectorAll("[data-admin-only='true']").forEach((node) => {
    if (user.role === "admin") {
      node.classList.remove("hidden");
      node.disabled = false;
    } else {
      node.classList.add("hidden");
      node.disabled = true;
    }
  });
  mentorOpsBox.classList.toggle("hidden", !["admin", "mentor"].includes(user.role));
  if (user.role === "admin") {
    assignOpsBox?.classList.remove("hidden");
    mentorActionOpsBox?.classList.add("hidden");
  } else if (user.role === "mentor") {
    assignOpsBox?.classList.add("hidden");
    mentorActionOpsBox?.classList.remove("hidden");
  }
}

function renderKpis(distribution) {
  const low = distribution.Low || 0;
  const medium = distribution.Medium || 0;
  const high = distribution.High || 0;
  kpiLow.textContent = low;
  kpiMedium.textContent = medium;
  kpiHigh.textContent = high;
  kpiTotal.textContent = low + medium + high;
}

function renderRiskDonut(distribution) {
  const low = distribution.Low || 0;
  const medium = distribution.Medium || 0;
  const high = distribution.High || 0;
  const total = low + medium + high || 1;
  const lowPct = (low / total) * 100;
  const mediumPct = (medium / total) * 100;
  const highPct = (high / total) * 100;
  riskDonut.innerHTML = `
    <div class="donut" style="background: conic-gradient(#16a34a 0 ${lowPct}%, #f59e0b ${lowPct}% ${lowPct + mediumPct}%, #dc2626 ${lowPct + mediumPct}% 100%);">
      <div class="donut-center">${total}<small>Total</small></div>
    </div>
    <ul class="donut-legend">
      <li><span class="dot low"></span>Low: ${low}</li>
      <li><span class="dot medium"></span>Medium: ${medium}</li>
      <li><span class="dot high"></span>High: ${high}</li>
    </ul>`;
}

function renderDriverStats(students) {
  const total = students.length || 1;
  const rows = [
    ["Attendance < 75%", students.filter((s) => Number(s.attendance) < 75).length, "#1d4ed8"],
    ["Marks < 60%", students.filter((s) => Number(s.marks) < 60).length, "#7c3aed"],
    ["Fees Overdue", students.filter((s) => String(s.fee_status).toLowerCase() === "overdue").length, "#ea580c"],
    ["High Risk", students.filter((s) => s.risk_level === "High").length, "#dc2626"],
  ];
  driverStats.innerHTML = rows
    .map(([label, count, color]) => {
      const pct = ((count / total) * 100).toFixed(1);
      return `<article class="driver-card" style="border-left-color:${color}">
        <h4>${label}</h4>
        <p>${count} students</p>
        <div class="mini-track"><div class="mini-fill" style="width:${pct}%; background:${color}"></div></div>
        <small>${pct}% of current cohort</small>
      </article>`;
    })
    .join("");
}

function renderStackedBars(target, rows) {
  if (!target) return;
  if (!rows.length) {
    target.innerHTML = "<div class='empty-state'>No data available.</div>";
    return;
  }
  target.innerHTML = rows
    .map((row) => {
      const total = row.low + row.medium + row.high;
      const safeTotal = total || 1;
      const lowPct = (row.low / safeTotal) * 100;
      const medPct = (row.medium / safeTotal) * 100;
      const highPct = (row.high / safeTotal) * 100;
      return `
      <div class="stacked-row">
        <div class="stacked-head">
          <strong>${escapeHtml(row.label)}</strong>
          <span>${total} students</span>
        </div>
        <div class="stacked-track">
          <div class="seg low" style="width:${lowPct}%"></div>
          <div class="seg medium" style="width:${medPct}%"></div>
          <div class="seg high" style="width:${highPct}%"></div>
        </div>
        <small>L: ${row.low} | M: ${row.medium} | H: ${row.high}</small>
      </div>`;
    })
    .join("");
}

function renderFeeRiskBreakdown(students) {
  const template = () => ({ low: 0, medium: 0, high: 0 });
  const buckets = {
    Paid: template(),
    Pending: template(),
    Overdue: template(),
  };
  students.forEach((s) => {
    const fee = String(s.fee_status || "").toLowerCase();
    const key = fee === "paid" ? "Paid" : fee === "overdue" ? "Overdue" : "Pending";
    const risk = String(s.risk_level || "");
    if (risk === "High") buckets[key].high += 1;
    else if (risk === "Medium") buckets[key].medium += 1;
    else buckets[key].low += 1;
  });
  const rows = Object.entries(buckets).map(([label, v]) => ({ label, ...v }));
  renderStackedBars(feeRiskChart, rows);
}

function renderAttendanceBands(students) {
  const template = () => ({ low: 0, medium: 0, high: 0 });
  const buckets = {
    "< 60%": template(),
    "60-74%": template(),
    "75-89%": template(),
    ">= 90%": template(),
  };
  students.forEach((s) => {
    const a = Number(s.attendance || 0);
    let key = ">= 90%";
    if (a < 60) key = "< 60%";
    else if (a < 75) key = "60-74%";
    else if (a < 90) key = "75-89%";
    const risk = String(s.risk_level || "");
    if (risk === "High") buckets[key].high += 1;
    else if (risk === "Medium") buckets[key].medium += 1;
    else buckets[key].low += 1;
  });
  const rows = Object.entries(buckets).map(([label, v]) => ({ label, ...v }));
  renderStackedBars(attendanceBandChart, rows);
}

function renderMentorWorkload(cases) {
  if (!mentorLoadChart) return;
  if (!cases.length) {
    mentorLoadChart.innerHTML = "<div class='empty-state'>No assigned cases yet.</div>";
    return;
  }
  const map = {};
  cases.forEach((c) => {
    const name = c.mentor_name || "Unassigned";
    map[name] = (map[name] || 0) + 1;
  });
  const rows = Object.entries(map).sort((a, b) => b[1] - a[1]);
  const max = Math.max(...rows.map((r) => r[1]), 1);
  mentorLoadChart.innerHTML = rows
    .map(([name, count]) => {
      const width = (count / max) * 100;
      return `
      <div class="bar-row">
        <div class="bar-head"><strong>${escapeHtml(name)}</strong><span>${count}</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:${width}%"></div></div>
      </div>`;
    })
    .join("");
}

function renderPriorityQueue(students) {
  if (!priorityQueueList) return;
  const top = [...students]
    .sort((a, b) => Number(b.risk_probability || 0) - Number(a.risk_probability || 0))
    .slice(0, 6);
  if (!top.length) {
    priorityQueueList.innerHTML = "<div class='empty-state'>No students in queue.</div>";
    return;
  }
  priorityQueueList.innerHTML = top
    .map(
      (s) => `<div class="priority-item">
        <div>
          <strong>${escapeHtml(s.name || s.student_id)}</strong>
          <small>${escapeHtml(s.student_id)} | ${Number(s.attendance).toFixed(1)}% attendance</small>
        </div>
        <span class="badge ${badgeClassForRisk(s.risk_level)}">${(Number(s.risk_probability) * 100).toFixed(1)}%</span>
      </div>`,
    )
    .join("");
}

function badgeClassForRisk(risk) {
  if (risk === "High") return "high";
  if (risk === "Medium") return "medium";
  return "low";
}

function renderStudents(list = allStudents) {
  const term = (studentSearch.value || "").trim().toLowerCase();
  const filtered = term
    ? list.filter((item) => item.student_id.toLowerCase().includes(term) || String(item.name || "").toLowerCase().includes(term))
    : list;
  if (!filtered.length) {
    studentsTableBody.innerHTML = "<tr><td colspan='7'>No student records found. Upload data from Data Intake.</td></tr>";
    return;
  }
  studentsTableBody.innerHTML = filtered
    .map((student) => {
      const riskClass = badgeClassForRisk(student.risk_level);
      return `
        <tr>
          <td>${escapeHtml(student.student_id)}</td>
          <td>${escapeHtml(student.name || `Student ${student.student_id}`)}</td>
          <td>${Number(student.attendance).toFixed(1)}%</td>
          <td>${Number(student.marks).toFixed(1)}%</td>
          <td>${escapeHtml(student.fee_status)}</td>
          <td><span class="badge ${riskClass}">${escapeHtml(student.risk_level)}</span></td>
          <td>${(Number(student.risk_probability) * 100).toFixed(1)}%</td>
        </tr>`;
    })
    .join("");
}

function renderPreviewStudents(previewStudents) {
  mentorPreviewBox.classList.remove("hidden");
  if (!previewStudents.length) {
    mentorPreviewBody.innerHTML = "<tr><td colspan='7'>No records in preview.</td></tr>";
    return;
  }
  mentorPreviewBody.innerHTML = previewStudents
    .map((student) => {
      const riskClass = badgeClassForRisk(student.risk_level);
      return `
      <tr>
        <td>${escapeHtml(student.student_id)}</td>
        <td>${escapeHtml(student.name)}</td>
        <td>${Number(student.attendance).toFixed(1)}%</td>
        <td>${Number(student.marks).toFixed(1)}%</td>
        <td>${escapeHtml(student.fee_status)}</td>
        <td><span class="badge ${riskClass}">${escapeHtml(student.risk_level)}</span></td>
        <td>${(Number(student.risk_probability) * 100).toFixed(1)}%</td>
      </tr>`;
    })
    .join("");
}

function mentorOptions(selectedMentorId) {
  return (
    "<option value=''>Select Mentor</option>" +
    mentors
      .map((mentor) => `<option value="${mentor.id}" ${selectedMentorId === mentor.id ? "selected" : ""}>${escapeHtml(mentor.name)}</option>`)
      .join("")
  );
}

async function assignMentor(caseId, mentorId) {
  await apiPost(`/api/cases/${caseId}/assign-mentor`, { mentor_id: mentorId });
  await loadCases();
}

async function updateCaseStatus(caseId, status) {
  await apiPost(`/api/cases/${caseId}/status`, { status });
  await loadCases();
}

async function addNote(caseId, note) {
  await apiPost(`/api/cases/${caseId}/notes`, { note });
  await loadCaseNotes(caseId);
}

async function sendAlert(caseId, recipientType) {
  await apiPost(`/api/cases/${caseId}/send-alert`, { recipient_type: recipientType });
  await loadAlerts();
}

async function loadCaseNotes(caseId) {
  const requestId = ++caseNotesRequestId;
  caseNotesBody.innerHTML = "<tr><td colspan='3'>Loading action history...</td></tr>";
  const data = await apiGet(`/api/cases/${caseId}/history`);
  if (requestId !== caseNotesRequestId || !selectedCase || selectedCase.id !== caseId) return;
  const uniqueHistory = dedupeHistory(data.history || []);
  if (!uniqueHistory.length) {
    caseNotesBody.innerHTML = "<tr><td colspan='3'>No action history yet for this case.</td></tr>";
    return;
  }
  caseNotesBody.innerHTML = uniqueHistory
    .map((n) => `<tr><td>${new Date(n.timestamp).toLocaleString()}</td><td>${escapeHtml(n.actor)}</td><td>${escapeHtml(n.event_type.toUpperCase() + ": " + n.description)}</td></tr>`)
    .join("");
}

function dedupeHistory(history) {
  const seen = new Set();
  return history.filter((item) => {
    const key = [item.timestamp, item.actor, item.event_type, item.description].join("|");
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function renderCaseCards() {
  const statusFilter = caseFilter.value;
  const cases = statusFilter ? allCases.filter((item) => item.case_status === statusFilter) : allCases;
  if (!cases.length) {
    caseListCards.innerHTML = "<div class='empty-state'>No intervention cases available.</div>";
    return;
  }
  caseListCards.innerHTML = cases
    .map(
      (c) => `<button class="case-card ${selectedCase && selectedCase.id === c.id ? "active" : ""}" data-case-id="${c.id}">
        <strong>${escapeHtml(c.student_name || c.student_id)}</strong>
        <span>${escapeHtml(c.case_status)}</span>
        <small>Priority: ${c.priority_score}</small>
      </button>`,
    )
    .join("");

  caseListCards.querySelectorAll(".case-card").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const caseId = Number(btn.getAttribute("data-case-id"));
      selectedCase = allCases.find((item) => item.id === caseId) || null;
      setRoute(`/app/interventions/${caseId}`);
      renderCaseCards();
    });
  });
}

async function renderInterventionRoute(route) {
  const detailMatch = route.match(/^\/app\/interventions\/(\d+)$/);
  if (!detailMatch) {
    selectedCase = null;
    caseNotesRequestId += 1;
    caseNotesBody.innerHTML = "";
    interventionsGrid.classList.remove("detail-only");
    interventionListPanel.classList.remove("hidden");
    interventionDetailPanel.classList.add("hidden");
    return;
  }

  const caseId = Number(detailMatch[1]);
  selectedCase = allCases.find((item) => item.id === caseId) || null;
  interventionsGrid.classList.add("detail-only");
  interventionListPanel.classList.add("hidden");
  interventionDetailPanel.classList.remove("hidden");
  renderSelectedCase();
  if (selectedCase) {
    await loadCaseNotes(caseId);
  } else {
    caseNotesRequestId += 1;
    caseNotesBody.innerHTML = "<tr><td colspan='3'>No action history yet for this case.</td></tr>";
  }
}

function renderSelectedCase() {
  if (!selectedCase) {
    caseDetailBox.classList.add("hidden");
    caseDetailTitle.textContent = "Case not found";
    caseNotesBody.innerHTML = "<tr><td colspan='3'>No action history yet for this case.</td></tr>";
    return;
  }
  caseDetailBox.classList.remove("hidden");
  caseDetailTitle.textContent = `${selectedCase.student_name || selectedCase.student_id} | ${selectedCase.case_status}`;
  caseSummary.innerHTML = `
    <p><strong>Student ID:</strong> ${escapeHtml(selectedCase.student_id)}</p>
    <p><strong>Name:</strong> ${escapeHtml(selectedCase.student_name || selectedCase.student_id)}</p>
    <p><strong>Attendance:</strong> ${Number(selectedCase.attendance).toFixed(1)}%</p>
    <p><strong>Marks:</strong> ${Number(selectedCase.marks).toFixed(1)}%</p>
    <p><strong>Fees:</strong> ${escapeHtml(selectedCase.fee_status)}</p>
    <p><strong>Risk:</strong> ${escapeHtml(selectedCase.risk_level)} (${(Number(selectedCase.risk_probability) * 100).toFixed(1)}%)</p>
    <p><strong>Assigned Mentor:</strong> ${escapeHtml(selectedCase.mentor_name || "Unassigned")}</p>
    <p><strong>Student Phone:</strong> ${escapeHtml(formatPhoneForDisplay(selectedCase.student_phone))}</p>
    <p><strong>Parent Phone:</strong> ${escapeHtml(formatPhoneForDisplay(selectedCase.parent_phone))}</p>
  `;
  detailMentorSelect.innerHTML = mentorOptions(selectedCase.mentor_id);
  detailStatusSelect.value = selectedCase.case_status;
  const canAssign = user.role === "admin";
  const canOperate = user.role === "mentor";
  [detailMentorSelect, detailAssignBtn].forEach((el) => (el.disabled = !canAssign));
  [detailStatusSelect, detailStatusBtn, detailNoteInput, detailNoteBtn, detailMentorAlertBtn, detailParentAlertBtn].forEach((el) => (el.disabled = !canOperate));
}

function renderAlerts() {
  if (!allAlerts.length) {
    alertsTableBody.innerHTML = "<tr><td colspan='6'>No alerts sent yet.</td></tr>";
    return;
  }
  alertsTableBody.innerHTML = allAlerts
    .slice(0, 50)
    .map(
      (a) => `<tr>
        <td>${new Date(a.created_at).toLocaleString()}</td>
        <td>#${a.case_id}</td>
        <td>${escapeHtml(a.recipient_type)}<br><small>${escapeHtml(formatPhoneForDisplay(a.recipient_phone))}</small></td>
        <td>SMS</td>
        <td>${escapeHtml(a.delivery_status)}</td>
        <td>${escapeHtml(a.provider)}</td>
      </tr>`,
    )
    .join("");
}

function renderUsers(users) {
  usersTableBody.innerHTML = users
    .map((u) => {
      const action = u.role === "mentor" ? `<button class="btn tiny remove-mentor-btn" data-user-id="${u.id}">Remove Mentor</button>` : "-";
      return `<tr><td>${escapeHtml(u.full_name)}</td><td>${escapeHtml(u.email)}</td><td>${escapeHtml(u.role)}</td><td>${action}</td></tr>`;
    })
    .join("");

  usersTableBody.querySelectorAll(".remove-mentor-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        const userId = btn.getAttribute("data-user-id");
        const response = await fetch(`/api/users/${userId}`, { method: "DELETE" });
        await parseApiResponse(response, `/api/users/${userId}`);
        await loadUsers();
        await loadMentors();
      } catch (error) {
        showStatus(mentorAdminStatus, error.message);
      }
    });
  });
}

async function loadMentors() {
  const data = await apiGet("/api/mentors");
  mentors = data.mentors;
}

async function loadStudentsAndRisk() {
  const [studentsData, distributionData] = await Promise.all([apiGet("/api/students"), apiGet("/api/risk-distribution")]);
  allStudents = studentsData.students;
  renderStudents();
  renderRiskDonut(distributionData.distribution);
  renderKpis(distributionData.distribution);
  renderDriverStats(allStudents);
  renderFeeRiskBreakdown(allStudents);
  renderAttendanceBands(allStudents);
  renderPriorityQueue(allStudents);
}

async function loadCases() {
  const data = await apiGet("/api/cases");
  allCases = data.cases;
  renderMentorWorkload(allCases);
  renderCaseCards();
  if (selectedCase) {
    selectedCase = allCases.find((item) => item.id === selectedCase.id) || null;
    renderSelectedCase();
  }
  if (window.location.pathname.startsWith("/app/interventions")) {
    await renderInterventionRoute(window.location.pathname);
  }
}

async function loadAlerts() {
  const data = await apiGet("/api/alerts");
  allAlerts = data.alerts;
  renderAlerts();
}

async function loadUsers() {
  if (user.role !== "admin") return;
  const data = await apiGet("/api/users");
  renderUsers(data.users);
}

async function loadStorageStatus() {
  if (user.role !== "admin" || !supabaseBadge) return;
  supabaseBadge.classList.remove("hidden", "connected", "disconnected");
  try {
    const data = await apiGet("/api/system/storage-status");
    const s = data.status || {};
    const hasTableErrors = Array.isArray(s.errors) && s.errors.length > 0;
    const hasInitError = Boolean(s?.init_errors?.auth_store);
    const connected = Boolean(s?.enabled?.auth_store && s?.enabled?.workflow_store && s?.enabled?.sync_client && !hasTableErrors && !hasInitError);
    supabaseBadge.classList.toggle("connected", connected);
    supabaseBadge.classList.toggle("disconnected", !connected);
    supabaseBadge.title = connected ? "Supabase connected" : "Supabase not connected";
  } catch (error) {
    supabaseBadge.classList.add("disconnected");
    supabaseBadge.title = `Supabase not connected: ${error.message}`;
  }
}

async function fullRefresh() {
  const jobs = [loadMentors(), loadStudentsAndRisk(), loadCases(), loadAlerts(), loadUsers()];
  const results = await Promise.allSettled(jobs);
  const failed = results.find((result) => result.status === "rejected");
  if (failed) {
    throw failed.reason;
  }
}

uploadForm?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const attendanceFile = document.getElementById("attendanceFile").files[0];
  const marksFile = document.getElementById("marksFile").files[0];
  const feesFile = document.getElementById("feesFile").files[0];
  if (!attendanceFile || !marksFile || !feesFile) return showStatus(uploadStatus, "Please select all three files.");
  setIntakeStep("files");
  showStatus(uploadStatus, "Files selected. Starting intake.");

  const formData = new FormData();
  formData.append("attendance_file", attendanceFile);
  formData.append("marks_file", marksFile);
  formData.append("fees_file", feesFile);
  try {
    setIntakeStep("process", ["files"]);
    uploadStatus.classList.remove("hidden");
    uploadStatus.textContent = "Processing upload: cleaning files, merging records, scoring risk, and syncing intervention cases.";
    const response = await fetch("/api/upload-datasets", { method: "POST", body: formData });
    const data = await parseApiResponse(response, "/api/upload-datasets");
    if (data.preview_students) {
      setIntakeStep("refresh", ["files", "process"]);
      showStatus(uploadStatus, data.message || "Preview generated.");
      renderPreviewStudents(data.preview_students);
      setIntakeStep(null, ["files", "process", "refresh"]);
    } else {
      mentorPreviewBox.classList.add("hidden");
      setIntakeStep("refresh", ["files", "process"]);
      uploadStatus.textContent = "Finalizing intake. Refreshing dashboard data.";
      await fullRefresh();
      setIntakeStep(null, ["files", "process", "refresh"]);
      showStatus(
        uploadStatus,
        `Pipeline complete: ${data.summary.merged_rows} students processed, ${data.case_sync_summary.synced_high_risk_cases} high-risk cases synced, ${data.case_sync_summary.auto_assigned_cases} auto-assigned.`,
      );
    }
  } catch (error) {
    resetIntakeProgress();
    showStatus(uploadStatus, error.message);
  }
});

studentSearch?.addEventListener("input", () => renderStudents());
caseFilter?.addEventListener("change", renderCaseCards);
caseBackBtn?.addEventListener("click", () => setRoute("/app/interventions"));

navButtons.forEach((button) => {
  button.addEventListener("click", () => {
    const route = button.dataset.route;
    if (button.dataset.adminOnly === "true" && user.role !== "admin") return;
    setRoute(route);
  });
});

window.addEventListener("popstate", () => activateRoute(window.location.pathname));

logoutBtn.addEventListener("click", async () => {
  await apiPost("/api/auth/logout");
  window.location.href = "/login";
});

detailAssignBtn?.addEventListener("click", async () => {
  if (!selectedCase || !detailMentorSelect.value) return showStatus(caseStatus, "Select a mentor.");
  try {
    await assignMentor(selectedCase.id, Number(detailMentorSelect.value));
    showStatus(caseStatus, "Mentor assigned.");
  } catch (error) {
    showStatus(caseStatus, error.message);
  }
});

detailStatusBtn?.addEventListener("click", async () => {
  if (!selectedCase) return;
  try {
    await updateCaseStatus(selectedCase.id, detailStatusSelect.value);
    showStatus(caseStatus, "Status updated.");
  } catch (error) {
    showStatus(caseStatus, error.message);
  }
});

detailNoteBtn?.addEventListener("click", async () => {
  if (!selectedCase) return;
  const note = detailNoteInput.value.trim();
  if (!note) return showStatus(caseStatus, "Enter note text.");
  try {
    await addNote(selectedCase.id, note);
    detailNoteInput.value = "";
    showStatus(caseStatus, "Note saved.");
  } catch (error) {
    showStatus(caseStatus, error.message);
  }
});

detailMentorAlertBtn?.addEventListener("click", async () => {
  if (!selectedCase) return;
  try {
    await sendAlert(selectedCase.id, "student");
    showStatus(caseStatus, "Student alert sent.");
  } catch (error) {
    showStatus(caseStatus, error.message);
  }
});

detailParentAlertBtn?.addEventListener("click", async () => {
  if (!selectedCase) return;
  try {
    await sendAlert(selectedCase.id, "parent");
    showStatus(caseStatus, "Parent alert sent.");
  } catch (error) {
    showStatus(caseStatus, error.message);
  }
});

addMentorForm?.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const payload = {
      full_name: document.getElementById("newMentorName").value,
      email: document.getElementById("newMentorEmail").value,
      phone: document.getElementById("newMentorPhone").value,
      password: document.getElementById("newMentorPassword").value,
    };
    const result = await apiPost("/api/users/mentors", payload);
    showStatus(mentorAdminStatus, `Mentor created: ${result.user.full_name}`);
    addMentorForm.reset();
    await loadUsers();
    await loadMentors();
  } catch (error) {
    showStatus(mentorAdminStatus, error.message);
  }
});

clearStudentsBtn?.addEventListener("click", async () => {
  try {
    const response = await fetch("/api/students", { method: "DELETE" });
    await parseApiResponse(response, "/api/students");
    showStatus(mentorAdminStatus, "All student data cleared. You can upload a fresh dataset in Data Intake.");
    selectedCase = null;
    await fullRefresh();
  } catch (error) {
    showStatus(mentorAdminStatus, error.message);
  }
});

async function bootstrap() {
  try {
    const me = await apiGet("/api/auth/me");
    user = me.user;
  } catch (error) {
    window.location.href = "/login";
    return;
  }

  userBadge.textContent = `${user.full_name} | ${user.role.toUpperCase()}`;
  applyRoleVisibility();
  await loadStorageStatus();
  activateRoute(window.location.pathname.startsWith("/app/interventions/") || window.location.pathname in pages ? window.location.pathname : "/app/overview");

  try {
    await fullRefresh();
    activateRoute(window.location.pathname.startsWith("/app/interventions/") || window.location.pathname in pages ? window.location.pathname : "/app/overview");
  } catch (error) {
    showStatus(caseStatus, error.message || "Some dashboard data could not be loaded.");
  }
}

bootstrap();
