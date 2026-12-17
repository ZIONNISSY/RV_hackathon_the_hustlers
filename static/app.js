const $ = id => document.getElementById(id);
const el = (tag, text = "", cls = "") => Object.assign(document.createElement(tag), {textContent: text, className: cls});
const time = t => new Date(t * 1000).toLocaleTimeString();
const FILTERS = {
  All: () => true,
  Active: s => s.status !== "Delivered",
  Delayed: s => !!s.delayed,
  Delivered: s => s.status === "Delivered"
};
let data = {flow: [], shipments: []}, filter = "All", seen = null, timer;
const cards = new Map(), open = new Set();

function toast(message) {
  $("toast").textContent = message;
  $("toast").className = "show";
  clearTimeout(timer);
  timer = setTimeout(() => $("toast").className = "", 3000);
}

async function post(url, body) {
  try {
    const r = await fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    if (!r.ok) toast((await r.json()).error);
    return r.ok;
  } catch {
    toast("Cannot reach the server. Check that app.py is running.");
    return false;
  }
}

// One card per shipment, updated in place so the truck can glide.
function makeCard(s) {
  const card = el("article"), road = el("div", "", "road"), stops = el("div", "", "stops");
  const fill = el("div", "", "fill"), truck = el("span", "🚚", "truck");
  const title = el("strong"), info = el("div"), actions = el("div");
  const details = el("details"), history = el("div");
  road.append(fill, truck);
  data.flow.forEach(f => stops.append(el("span", f)));
  for (const [label, action] of [["Move to next stage", "advance"], ["Mark delayed", "delay"]]) {
    const b = el("button", label);
    b.onclick = () => post("/api/update", {id: s.id, action});
    actions.append(b);
  }
  details.append(el("summary", "Tracking history"), history);
  details.ontoggle = () => details.open ? open.add(s.id) : open.delete(s.id);
  card.append(title, info, road, stops, actions, details);
  return {card, fill, truck, title, info, actions, history, version: 0};
}

function updateCard(c, s) {
  const percent = data.flow.indexOf(s.status) / (data.flow.length - 1) * 100;
  const done = s.status === "Delivered";
  c.title.textContent = `${s.id}: ${s.customer}`;
  c.info.textContent = `${s.reams} reams to ${s.destination}. ${s.delayed ? "Delayed at" : "Status:"} ${s.status}`;
  c.fill.style.width = c.truck.style.left = percent + "%";
  c.actions.hidden = done;
  c.history.replaceChildren(...s.history.map(h => el("div", `${time(h.at)}  ${h.note}`)));
  const changed = c.version && c.version !== s.history.length;
  c.version = s.history.length;
  c.card.className = done ? "done" : s.delayed ? "late" : "";
  if (changed) {
    void c.card.offsetWidth; // restart the highlight
    c.card.classList.add("changed");
  }
}

function render() {
  $("filters").replaceChildren(...Object.entries(FILTERS).map(([name, test]) => {
    const b = el("button", name);
    b.prepend(el("b", data.shipments.filter(test).length));
    b.setAttribute("aria-pressed", name === filter);
    b.onclick = () => { filter = name; render(); };
    return b;
  }));
  const q = $("find").value.toLowerCase();
  const shown = data.shipments.filter(s => FILTERS[filter](s) &&
    `${s.id} ${s.customer} ${s.destination}`.toLowerCase().includes(q));
  const nodes = shown.map(s => {
    if (!cards.has(s.id)) cards.set(s.id, makeCard(s));
    const c = cards.get(s.id);
    updateCard(c, s);
    return c.card;
  });
  $("list").replaceChildren(...(nodes.length ? nodes : [el("p", "No shipments match. Change the filter or search.")]));
  const events = data.shipments.flatMap(s => s.history.map(h => ({...h, who: `${s.id} ${s.customer}`})));
  events.sort((a, b) => b.at - a.at);
  $("feed").replaceChildren(...events.slice(0, 10).map(e => el("li", `${time(e.at)}  ${e.who}: ${e.note}`)));
  if (seen !== null && events.length > seen) toast(`${events[0].who}: ${events[0].note}`);
  seen = events.length;
}

$("new").onsubmit = async e => {
  e.preventDefault();
  const form = e.target;
  if (await post("/api/shipments", Object.fromEntries(new FormData(form)))) form.reset();
};
$("find").oninput = render;

const stream = new EventSource("/api/stream");
stream.onmessage = e => {
  data = JSON.parse(e.data);
  $("live").textContent = "● Live";
  render();
};
stream.onerror = () => $("live").textContent = "Connection lost. Retrying…";
