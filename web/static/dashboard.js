// Live KPI dashboard — polls /api/stats every 5 seconds.
const LABELS = {
  open: "Still waiting", matched: "Helper found",
  escalated: "URGENT — needs a person", researching: "Looking into it",
  prior_contact: "We talked before", contacted: "Contacted",
};

async function refresh() {
  let data;
  try {
    const r = await fetch("/api/stats");
    if (r.status === 401 || r.redirected) { location.href = "/login"; return; }
    data = await r.json();
  } catch { return; }

  for (const [k, v] of Object.entries(data.kpis)) {
    const el = document.querySelector(`[data-k="${k}"]`);
    if (!el) continue;
    if (el.textContent !== String(v) && el.textContent !== "–") {
      el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump");
    }
    el.textContent = v;
  }

  const tb = document.querySelector("#feed tbody");
  tb.innerHTML = "";
  for (const i of data.feed) {
    const urgent = i.urgency === "high" ? ' <span class="urgent-flag">⚡</span>' : "";
    const ago = i.ago_minutes < 60 ? `${i.ago_minutes}m ago`
      : `${Math.round(i.ago_minutes / 60)}h ago`;
    tb.insertAdjacentHTML("beforeend", `
      <tr>
        <td>${i.kind === "funding_lead" ? "funder" : i.kind}${urgent}</td>
        <td><strong>${esc(i.what || "")}</strong></td>
        <td>${esc(i.location || "—")}</td>
        <td><span class="tag ${i.status}">${LABELS[i.status] || i.status}</span></td>
        <td class="muted">${i.permalink ? `<a href="${i.permalink}" target="_blank">open in Slack</a> · ` : ""}${ago}</td>
      </tr>`);
  }
  if (!data.feed.length)
    tb.innerHTML = '<tr><td colspan="5" class="muted">Nothing tracked yet — post in Slack or run /corehive sync.</td></tr>';
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

refresh();
setInterval(refresh, 5000);
