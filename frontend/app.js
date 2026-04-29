const form = document.getElementById("predictionForm");
const uploadForm = document.getElementById("uploadForm");
const resultBox = document.getElementById("predictionResult");
const alertBox = document.getElementById("riskAlert");
const studentsTableBody = document.getElementById("studentsTableBody");
const riskGraph = document.getElementById("riskGraph");
const trainBtn = document.getElementById("trainBtn");
const uploadStatus = document.getElementById("uploadStatus");

function badgeClassForRisk(risk) {
  if (risk === "High") return "high";
  if (risk === "Medium") return "medium";
  return "low";
}

function showPredictionResult(riskLevel, riskProbability) {
  const probabilityPercent = (riskProbability * 100).toFixed(1);
  resultBox.classList.remove("hidden");
  resultBox.textContent = `Predicted Dropout Risk: ${riskLevel} (${probabilityPercent}%)`;

  if (riskLevel === "High") {
    alertBox.classList.remove("hidden");
    alertBox.textContent = "Alert: This student is at HIGH dropout risk. Immediate intervention is recommended.";
  } else {
    alertBox.classList.add("hidden");
    alertBox.textContent = "";
  }
}

function renderStudentsTable(students) {
  studentsTableBody.innerHTML = "";

  students.forEach((student) => {
    const row = document.createElement("tr");
    const riskClass = badgeClassForRisk(student.risk_level);
    row.innerHTML = `
      <td>${student.student_id}</td>
      <td>${student.attendance}%</td>
      <td>${student.marks}%</td>
      <td>${student.fee_status}</td>
      <td><span class="badge ${riskClass}">${student.risk_level}</span></td>
      <td>${(student.risk_probability * 100).toFixed(1)}%</td>
    `;
    studentsTableBody.appendChild(row);
  });
}

function renderRiskGraph(distribution) {
  const entries = [
    { key: "Low", color: "var(--low)" },
    { key: "Medium", color: "var(--medium)" },
    { key: "High", color: "var(--high)" },
  ];

  const total = Object.values(distribution).reduce((sum, val) => sum + val, 0) || 1;
  riskGraph.innerHTML = "";

  entries.forEach((entry) => {
    const value = distribution[entry.key] || 0;
    const percent = ((value / total) * 100).toFixed(1);

    const row = document.createElement("div");
    row.className = "graph-row";
    row.innerHTML = `
      <strong>${entry.key}</strong>
      <div class="graph-track">
        <div class="graph-fill" style="width:${percent}%; background:${entry.color};"></div>
      </div>
      <span>${value}</span>
    `;
    riskGraph.appendChild(row);
  });
}

async function fetchStudents() {
  const response = await fetch("/api/students");
  const data = await response.json();
  if (!data.success) throw new Error(data.message || "Failed to fetch student data.");
  renderStudentsTable(data.students);
}

async function fetchRiskDistribution() {
  const response = await fetch("/api/risk-distribution");
  const data = await response.json();
  if (!data.success) throw new Error(data.message || "Failed to fetch risk distribution.");
  renderRiskGraph(data.distribution);
}

async function refreshDashboard() {
  try {
    await Promise.all([fetchStudents(), fetchRiskDistribution()]);
  } catch (error) {
    resultBox.classList.remove("hidden");
    resultBox.textContent = error.message;
  }
}

uploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();

  const attendanceFile = document.getElementById("attendanceFile").files[0];
  const marksFile = document.getElementById("marksFile").files[0];
  const feesFile = document.getElementById("feesFile").files[0];

  if (!attendanceFile || !marksFile || !feesFile) {
    uploadStatus.classList.remove("hidden");
    uploadStatus.textContent = "Please choose all 3 CSV files.";
    return;
  }

  const formData = new FormData();
  formData.append("attendance_file", attendanceFile);
  formData.append("marks_file", marksFile);
  formData.append("fees_file", feesFile);

  try {
    const response = await fetch("/api/upload-datasets", {
      method: "POST",
      body: formData,
    });
    const data = await response.json();
    if (!data.success) throw new Error(data.message || "Upload failed.");

    const summary = data.summary;
    uploadStatus.classList.remove("hidden");
    uploadStatus.textContent =
      `Upload complete: ${summary.merged_rows} merged students. ` +
      `Training source: ${summary.training_source}.`;

    await refreshDashboard();
  } catch (error) {
    uploadStatus.classList.remove("hidden");
    uploadStatus.textContent = error.message;
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();

  const payload = {
    attendance: Number(document.getElementById("attendance").value),
    marks: Number(document.getElementById("marks").value),
    fee_status: document.getElementById("feeStatus").value,
  };

  try {
    const response = await fetch("/api/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    const data = await response.json();
    if (!data.success) throw new Error(data.message || "Prediction failed.");

    showPredictionResult(data.prediction.risk_level, data.prediction.risk_probability);
    await refreshDashboard();
  } catch (error) {
    resultBox.classList.remove("hidden");
    resultBox.textContent = error.message;
    alertBox.classList.add("hidden");
  }
});

trainBtn.addEventListener("click", async () => {
  try {
    const response = await fetch("/api/train", { method: "POST" });
    const data = await response.json();
    if (!data.success) throw new Error(data.message || "Training failed.");
    resultBox.classList.remove("hidden");
    resultBox.textContent = `Model trained: ${data.stats.rows} records processed.`;
    await refreshDashboard();
  } catch (error) {
    resultBox.classList.remove("hidden");
    resultBox.textContent = error.message;
  }
});

refreshDashboard();
