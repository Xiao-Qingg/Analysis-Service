const DEFAULT_TOKEN = "local-dev-token";

let trendChart = null;
let sourceChart = null;

async function fetchJson(url) {
  const res = await fetch(url);

  if (!res.ok) {
    throw new Error(`${res.status}`);
  }

  return await res.json();
}

function buildTrendChart(labels, data) {

  const ctx = document
    .getElementById("trend-chart")
    .getContext("2d");

  if (trendChart) {
    trendChart.destroy();
  }

  trendChart = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [{
        label: "Events",
        data
      }]
    }
  });
}

function buildSourceChart(sources) {

  const ctx = document
    .getElementById("source-chart")
    .getContext("2d");

  if (sourceChart) {
    sourceChart.destroy();
  }

  sourceChart = new Chart(ctx, {
    type: "doughnut",
    data: {
      labels: Object.keys(sources),
      datasets: [{
        data: Object.values(sources)
      }]
    }
  });
}

function renderDailyRows(rows) {

  const tbody = document.getElementById("daily-rows");

  tbody.innerHTML = "";

  rows.forEach(row => {

    tbody.innerHTML += `
      <tr>
        <td>${row.date}</td>
        <td>${row.events}</td>
        <td>${row.event_types ?? 0}</td>
      </tr>
    `;
  });
}

async function loadDashboard() {

  try {

    const [
      summary,
      eventTypes,
      dailyReports
    ] = await Promise.all([
      fetchJson("/analytics/summary"),
      fetchJson("/analytics/event-types"),
      fetchJson("/analytics/reports/daily")
    ]);

    document.getElementById("event-count")
      .textContent = summary.totalEvents;

    document.getElementById("source-count")
      .textContent = Object.keys(summary.sources).length;

    document.getElementById("event-types-count")
      .textContent = Object.keys(eventTypes).length;

    renderDailyRows(dailyReports);

    buildTrendChart(
      dailyReports.map(x => x.date),
      dailyReports.map(x => x.events)
    );

    buildSourceChart(summary.sources);

  } catch (err) {
    console.error(err);
  }
}

async function submitEvent(e) {

  e.preventDefault();

  const result =
    document.getElementById("event-result");

  try {

    const payload = {
      eventId:
        document.getElementById("eventId").value,

      eventType:
        document.getElementById("eventType").value,

      sourceService:
        document.getElementById("sourceService").value,

      occurredAt:
        document.getElementById("occurredAt").value,

      payload:
        JSON.parse(
          document.getElementById("payload").value
        )
    };

    const response = await fetch(
      "/analytics/events",
      {
        method: "POST",
        headers: {
          "Content-Type":
            "application/json",

          "Authorization":
            `Bearer ${DEFAULT_TOKEN}`
        },
        body: JSON.stringify(payload)
      }
    );

    if (!response.ok) {
      throw new Error("Submit failed");
    }

    result.className = "success";
    result.textContent =
      "Event submitted successfully";

    loadDashboard();

  } catch (err) {

    result.className = "error";
    result.textContent = err.message;
  }
}

document
  .getElementById("event-form")
  .addEventListener(
    "submit",
    submitEvent
  );

document
  .getElementById("refresh-btn")
  .addEventListener(
    "click",
    loadDashboard
  );

loadDashboard();
setInterval(loadDashboard, 60000);