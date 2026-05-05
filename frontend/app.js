const state = {
  charts: {},
  payload: null,
};

const CATEGORY_CONFIG = {
  economic: { label: "Economic", color: "#ff7a59" },
  social: { label: "Social", color: "#24c6dc" },
  infrastructure: { label: "Infrastructure", color: "#fbd786" },
  institutional: { label: "Institutional", color: "#9b8cff" },
};

async function fetchJSON(url) {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`Request failed: ${response.status}`);
  }
  return response.json();
}

function buildChart(ctx, label, color) {
  return new Chart(ctx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: `${label} (actual)`,
          data: [],
          borderColor: color,
          backgroundColor: "transparent",
          borderWidth: 2,
          tension: 0.35,
        },
        {
          label: `${label} (forecast)`,
          data: [],
          borderColor: color,
          backgroundColor: "transparent",
          borderWidth: 2,
          borderDash: [6, 6],
          tension: 0.35,
        },
      ],
    },
    options: {
      plugins: {
        legend: { labels: { color: "#d7e0ea" } },
      },
      scales: {
        x: { ticks: { color: "#9fb0c2" }, grid: { color: "rgba(255,255,255,0.05)" } },
        y: {
          ticks: { color: "#9fb0c2" },
          grid: { color: "rgba(255,255,255,0.05)" },
          min: 0,
          max: 100,
        },
      },
    },
  });
}

function updateChart(category, years, actual, forecast) {
  const chart = state.charts[category];
  chart.data.labels = years;
  chart.data.datasets[0].data = actual;
  chart.data.datasets[1].data = forecast;
  chart.update();
}

function buildSeries(categoryKey, payload) {
  const categoryIndex = payload.category_index[categoryKey];
  const years = payload.years;
  const lastActual = payload.last_actual_year;
  const actual = [];
  const forecast = [];
  years.forEach((year) => {
    const value = categoryIndex[String(year)];
    if (year <= lastActual) {
      actual.push(value);
      forecast.push(null);
    } else {
      actual.push(null);
      forecast.push(value);
    }
  });
  return { years, actual, forecast };
}

function updateSummary(payload) {
  const container = document.getElementById("summaryCards");
  container.innerHTML = "";
  Object.keys(CATEGORY_CONFIG).forEach((key) => {
    const year = payload.years[payload.years.length - 1];
    const value = payload.category_index[key][String(year)];
    const card = document.createElement("div");
    card.className = "summary-card";
    card.innerHTML = `<h3>${CATEGORY_CONFIG[key].label} 2030</h3><span>${value !== null && value !== undefined ? value.toFixed(1) : "n/a"}</span>`;
    container.appendChild(card);
  });
}

async function loadCountry(country) {
  const payload = await fetchJSON(`/api/series?country=${country}`);
  state.payload = payload;
  updateSummary(payload);
  Object.keys(CATEGORY_CONFIG).forEach((key) => {
    const series = buildSeries(key, payload);
    updateChart(key, series.years, series.actual, series.forecast);
  });
}

async function loadCountries() {
  const data = await fetchJSON("/api/countries");
  const select = document.getElementById("countrySelect");
  data.countries.forEach((country) => {
    const option = document.createElement("option");
    option.value = country.id;
    option.textContent = `${country.name} (${country.id})`;
    select.appendChild(option);
  });
  select.value = "IND";
  select.addEventListener("change", (event) => {
    loadCountry(event.target.value);
  });
  await loadCountry(select.value);
}

function renderList(elementId, items, formatter) {
  const container = document.getElementById(elementId);
  container.innerHTML = "";
  items.forEach((item) => {
    const li = document.createElement("li");
    li.innerHTML = formatter(item);
    container.appendChild(li);
  });
}

async function loadLive() {
  const yahoo = await fetchJSON("/api/live/yahoo");
  renderList("yahooList", yahoo.symbols, (item) => {
    return `${item.symbol}: ${item.regularMarketPrice ?? "n/a"}`;
  });

  const youtube = await fetchJSON("/api/live/youtube");
  renderList("youtubeList", youtube.entries.slice(0, 5), (item) => {
    return `<a href="${item.url}" target="_blank" rel="noopener">${item.title}</a>`;
  });

  const reddit = await fetchJSON("/api/live/reddit");
  renderList("redditList", reddit.posts.slice(0, 5), (item) => {
    return `<a href="${item.url}" target="_blank" rel="noopener">${item.title}</a>`;
  });

  const gdelt = await fetchJSON("/api/live/gdelt");
  renderList("gdeltList", gdelt.articles.slice(0, 5), (item) => {
    return `<a href="${item.url}" target="_blank" rel="noopener">${item.title}</a>`;
  });

  const wiki = await fetchJSON("/api/live/wikipedia?title=Economy");
  renderList("wikiList", [wiki], (item) => {
    return `${item.title}: ${item.last_day ?? "n/a"} views (last day), avg ${item.avg_7d ?? "n/a"}`;
  });

  const coingecko = await fetchJSON("/api/live/coingecko");
  renderList("coingeckoList", [coingecko], (item) => {
    const cap = item.market_cap_usd ? `$${Math.round(item.market_cap_usd).toLocaleString()}` : "n/a";
    const change = item.market_cap_change_24h ?? "n/a";
    const btc = item.btc_dominance ?? "n/a";
    return `Market cap: ${cap} | 24h: ${change}% | BTC dom: ${btc}%`;
  });
}

async function loadMethodology() {
  const data = await fetchJSON("/api/methodology");
  const el = document.getElementById("methodology");
  el.innerHTML = `
    <strong>Methodology</strong><br />
    Window: ${data.window}<br />
    Models: ${data.models.join(" + ")}<br />
    Normalization: ${data.normalization}<br />
    Sources: ${data.sources.join(", ")}
  `;
}

function initCharts() {
  Object.entries(CATEGORY_CONFIG).forEach(([key, cfg]) => {
    const canvas = document.getElementById(`chart${cfg.label}`);
    if (canvas) {
      state.charts[key] = buildChart(canvas.getContext("2d"), cfg.label, cfg.color);
    }
  });
}

async function init() {
  initCharts();
  await loadCountries();
  await loadMethodology();
  await loadLive();
  setInterval(loadLive, 5 * 60 * 1000);
}

init().catch((error) => {
  console.error(error);
});
