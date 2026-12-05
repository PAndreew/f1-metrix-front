import {
  forceSimulation,
  forceLink,
  forceManyBody,
  forceCollide,
  forceX,
  forceY,
} from "d3-force";
import { createCombobox } from "./combobox.js";

const width = 900,
  height = 500;
const svgNS = "http://www.w3.org/2000/svg";

function graphData(seasons, names) {
  const drivers = new Map(),
    pairs = new Map();
  for (const [year, members, links] of seasons) {
    for (const id of members) {
      if (!drivers.has(id))
        drivers.set(id, { id, name: names[id], first: year, last: year });
      drivers.get(id).last = year;
    }
    for (const [a, b, count] of links) {
      const key = `${a},${b}`;
      if (!pairs.has(key)) pairs.set(key, { source: a, target: b, count: 0 });
      pairs.get(key).count += count;
    }
  }
  const nodes = [...drivers.values()],
    edges = [...pairs.values()];
  const crowded = nodes.length > 100;
  const first = seasons[0][0],
    last = seasons.at(-1)[0];
  const centerX = (d) =>
    first === last
      ? width / 2
      : 80 +
        ((width - 160) * ((d.first + d.last) / 2 - first)) / (last - first);
  forceSimulation(nodes)
    .stop()
    .force(
      "links",
      forceLink(edges)
        .id((d) => d.id)
        .distance(crowded ? 22 : 52),
    )
    .force("charge", forceManyBody().strength(crowded ? -9 : -90))
    .force("collision", forceCollide(crowded ? 6 : 22))
    .force("y", forceY(height / 2).strength(0.047))
    .force("x", forceX(centerX).strength(crowded ? 0.25 : 0.047))
    .tick(150);
  // Fit the static layout to the drawing area without clipping any dots.
  for (const [axis, size] of [
    ["x", width],
    ["y", height],
  ]) {
    const values = nodes.map((d) => d[axis]);
    const min = Math.min(...values),
      span = Math.max(...values) - min;
    for (const d of nodes)
      d[axis] = span ? 35 + ((size - 70) * (d[axis] - min)) / span : size / 2;
  }
  return { nodes, edges, crowded };
}

export function teammatesView(host, network) {
  if (!network?.seasons.length) {
    host.textContent = "Teammate data isn’t available in this publication.";
    return;
  }
  const { names, seasons } = network;
  host.innerHTML = `<p>Each dot is a driver. A line connects drivers who raced for the same entrant and constructor in at least one Grand Prix. Select a dot or search for a driver to highlight their direct teammates.</p>
    <div class="controls teammate-controls">
      <label>Season <select aria-label="Teammate graph season"></select></label>
      <div class="teammate-picker"></div>
      <button type="button" class="quiet teammate-reset" disabled>Clear selection</button>
    </div>
    <div class="teammate-graph" role="group" aria-label="Driver teammate graph">
      <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true"></svg>
      <div class="teammate-dots"></div>
    </div>
    <p class="teammate-status" role="status"></p>
    <ul class="teammate-list" aria-label="Direct teammates" hidden></ul>`;
  const season = host.querySelector("select"),
    pickerHost = host.querySelector(".teammate-picker");
  const graph = host.querySelector(".teammate-graph"),
    dots = graph.querySelector(".teammate-dots"),
    svg = graph.querySelector("svg");
  const reset = host.querySelector(".teammate-reset"),
    status = host.querySelector(".teammate-status"),
    list = host.querySelector(".teammate-list");
  season.add(new Option("All seasons", "all"));
  for (const [year] of [...seasons].reverse())
    season.add(new Option(year, year));
  season.value = String(seasons.at(-1)[0]);
  let selected = null,
    picker,
    data;

  function select(id, updatePicker = true) {
    selected = id;
    if (updatePicker) picker.set(id === null ? "" : String(id));
    const mates = new Map();
    for (const edge of data.edges) {
      const { source, target, element, count } = edge;
      const other =
        source.id === id ? target : target.id === id ? source : null;
      if (other) mates.set(other.id, { ...other, count });
      element.classList.toggle("is-active", other !== null);
      element.classList.toggle("is-dimmed", id !== null && other === null);
      // Draw highlighted lines on top of dimmed links.
      if (other) svg.append(element);
    }
    for (const driver of data.nodes) {
      const active = driver.id === id;
      driver.element.setAttribute("aria-pressed", String(active));
      driver.element.classList.toggle("is-neighbor", mates.has(driver.id));
      driver.element.classList.toggle(
        "is-dimmed",
        id !== null && !active && !mates.has(driver.id),
      );
    }
    reset.disabled = id === null;
    list.replaceChildren();
    list.hidden = mates.size === 0;
    if (id === null) {
      status.textContent = `${data.nodes.length} drivers · ${data.edges.length} teammate pairs`;
      return;
    }
    status.textContent = `${names[id]} · ${mates.size} direct teammate${mates.size === 1 ? "" : "s"}`;
    for (const mate of [...mates.values()].sort(
      (a, b) => b.count - a.count || a.name.localeCompare(b.name),
    )) {
      const item = document.createElement("li"),
        button = document.createElement("button");
      button.type = "button";
      button.textContent = `${mate.name} · ${mate.count} GP${mate.count === 1 ? "" : "s"}`;
      button.onclick = () => {
        select(mate.id);
        mate.element.focus({ preventScroll: true });
      };
      item.append(button);
      list.append(item);
    }
  }

  function draw() {
    data = graphData(
      season.value === "all"
        ? seasons
        : seasons.filter(([y]) => String(y) === season.value),
      names,
    );
    graph.classList.toggle("is-crowded", data.crowded);
    const drivers = [...data.nodes].sort((a, b) =>
      a.name.localeCompare(b.name),
    );
    svg.replaceChildren(
      ...data.edges.map((edge) => {
        const line = (edge.element = document.createElementNS(svgNS, "line"));
        for (const [attr, value] of Object.entries({
          x1: edge.source.x,
          y1: edge.source.y,
          x2: edge.target.x,
          y2: edge.target.y,
        }))
          line.setAttribute(attr, value.toFixed(2));
        return line;
      }),
    );
    dots.replaceChildren(
      ...drivers.map((driver) => {
        const button = (driver.element = document.createElement("button"));
        button.type = "button";
        button.style.left = `${(driver.x / width) * 100}%`;
        button.style.top = `${(driver.y / height) * 100}%`;
        button.setAttribute("aria-label", driver.name);
        button.tabIndex = data.crowded ? -1 : 0;
        const label = document.createElement("span");
        label.className = driver.x > width * 0.72 ? "label-left" : "";
        label.textContent = driver.name;
        button.append(label);
        button.onclick = () =>
          select(selected === driver.id ? null : driver.id);
        return button;
      }),
    );
    if (!drivers.some((d) => d.id === selected)) selected = null;
    picker?.destroy();
    picker = createCombobox(pickerHost, {
      label: "a driver in the teammate graph",
      options: [
        { value: "", label: "Find a driver…" },
        ...drivers.map(({ id, name }) => ({ value: String(id), label: name })),
      ],
      onChange: (value) => select(value === "" ? null : Number(value), false),
    });
    select(selected);
  }

  season.onchange = draw;
  reset.onclick = () => {
    select(null);
    pickerHost.querySelector(".combo-button").focus();
  };
  graph.onclick = (event) => {
    if (!event.target.closest("button")) select(null);
  };
  graph.onkeydown = (event) => {
    if (event.key === "Escape") select(null);
  };
  draw();
  return () => picker.destroy();
}
