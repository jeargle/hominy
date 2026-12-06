// Graph view: the neighbourhood of one element, drawn with d3-force.
// Data comes from GET /api/elements/<uuid>/graph?depth=N&project=P: a graph
// always stays inside one project. Centered on a project, it shows all of
// the project's members (the project itself isn't a node).
// Click a node to see its details, double-click it to center on it, drag to
// move it; click a relationship edge to open it.
(function () {
  "use strict";
  const cfg = window.HOMINY_GRAPH;
  const svg = d3.select("#graph");
  const panel = document.getElementById("graph-panel");
  const statusEl = document.getElementById("graph-status");
  const tableEl = document.getElementById("graph-table");
  const titleEl = document.getElementById("graph-title");
  const depthEl = document.getElementById("graph-depth");
  const projectEl = document.getElementById("graph-project");
  const toggles = document.querySelectorAll("#type-toggles input[type=checkbox]");

  const HIDDEN_KEY = "hominy.graph.hidden";
  let hidden = new Set(JSON.parse(localStorage.getItem(HIDDEN_KEY) || "[]"));
  let center = cfg.center;
  let depth = cfg.depth;
  let project = cfg.project; // uuid of the project the graph is in
  const isProjectGraph = () => center === project;
  let data = null;
  let simulation = null;
  let selected = null; // uuid of the node shown in the side panel
  let visible = { nodes: [], edges: [] };

  toggles.forEach((box) => {
    box.checked = !hidden.has(box.value);
    box.addEventListener("change", () => {
      if (box.checked) hidden.delete(box.value);
      else hidden.add(box.value);
      localStorage.setItem(HIDDEN_KEY, JSON.stringify([...hidden]));
      draw();
    });
  });
  depthEl.addEventListener("change", () => {
    depth = +depthEl.value;
    load(center, true);
  });
  const showControls = () => {
    // Depth means nothing for a project graph (it's every member).
    depthEl.closest("label").hidden = isProjectGraph();
    if (projectEl) projectEl.closest("label").hidden = isProjectGraph();
  };
  if (projectEl) {
    projectEl.addEventListener("change", () => {
      project = projectEl.value;
      load(center, true);
    });
  }
  const scopeEl = document.getElementById("graph-scope");
  function showScope() {
    if (!scopeEl || !project) return;
    const name = esc(cfg.projects[project] || "this project");
    scopeEl.innerHTML = isProjectGraph()
      ? "Every member of this project and the links between them."
      : `In project <a href="/projects/${project}">${name}</a> (<a href="${prefix || `/projects/${project}`}/graph/${project}">whole project graph</a>).`;
  }
  window.addEventListener("popstate", (e) => {
    if (e.state && e.state.center) {
      depth = e.state.depth;
      depthEl.value = depth;
      project = e.state.project;
      if (projectEl && project) projectEl.value = project;
      load(e.state.center, false);
    }
  });
  // Inside a project (cfg.prefix is /projects/<uuid>), every page and link
  // stays in it; otherwise the project is a query parameter.
  const prefix = cfg.prefix || "";
  const pageUrl = () =>
    `${prefix}/graph/${center}?depth=${depth}` + (project && !prefix ? `&project=${project}` : "");

  const urlFor = (node) =>
    cfg.plurals[node.type] ? `${prefix}/${cfg.plurals[node.type]}/${node.uuid}` : `${prefix}/elements/${node.uuid}`;
  const nameOf = (node) => node.name || `${cfg.labels[node.type] || node.type} ${node.uuid.slice(0, 8)}`;
  const esc = (s) =>
    String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  async function load(uuid, push) {
    statusEl.textContent = "Loading...";
    const scope = project && uuid !== project ? `&project=${project}` : "";
    const response = await fetch(`/api/elements/${uuid}/graph?depth=${depth}${scope}`);
    if (!response.ok) {
      statusEl.textContent = `Couldn't load the graph (${response.status}).`;
      return;
    }
    data = await response.json();
    center = data.center;
    project = data.project;
    const c = data.nodes.find((n) => n.uuid === center);
    const title = c
      ? { name: nameOf(c), href: urlFor(c) }
      : { name: cfg.projects[center] || "Project", href: `/projects/${center}` };
    titleEl.textContent = title.name;
    titleEl.href = title.href;
    document.title = `Graph: ${title.name} · hominy`;
    showControls();
    showScope();
    selected = center;
    if (push) history.pushState({ center, depth, project }, "", pageUrl());
    draw();
  }

  async function showPanel(node) {
    selected = node.uuid;
    svg.selectAll(".node").classed("is-selected", (d) => d.uuid === selected);
    const label = cfg.labels[node.type] || node.type;
    const isCenter = node.uuid === center;
    const byId = new Map(visible.nodes.map((n) => [n.uuid, n]));
    const links = visible.edges
      .map((e) => {
        const s = e.source.uuid || e.source;
        const t = e.target.uuid || e.target;
        if (s !== node.uuid && t !== node.uuid) return null;
        const other = byId.get(s === node.uuid ? t : s);
        const arrow = e.undirected ? "↔" : s === node.uuid ? "→" : "←";
        return other
          ? `<li>${arrow} <span class="kind">${esc(e.kind)}</span> ` +
              `<a href="#" data-select="${other.uuid}">${esc(nameOf(other))}</a></li>`
          : null;
      })
      .filter(Boolean);
    panel.innerHTML =
      `<p><span class="dot type-${esc(node.type)}"></span>${esc(label)}` +
      (isCenter ? " · center" : "") +
      `</p><h2>${esc(nameOf(node))}</h2>` +
      `<div id="panel-extra"></div>` +
      `<p><a class="button" href="${urlFor(node)}">Open details</a>` +
      (isCenter ? "" : ` <button type="button" id="recenter">Center here</button>`) +
      `</p>` +
      (links.length ? `<h3>Connections shown</h3><ul class="plain">${links.join("")}</ul>` : "") +
      `<p class="muted">Click a node to see it here, double-click to center on it, drag to move it. Click a labelled line to open that relationship.</p>`;
    const btn = document.getElementById("recenter");
    if (btn) btn.addEventListener("click", () => load(node.uuid, true));
    panel.querySelectorAll("[data-select]").forEach((a) =>
      a.addEventListener("click", (e) => {
        e.preventDefault();
        const n = byId.get(a.dataset.select);
        if (n) showPanel(n);
      })
    );
    // Fill in the element's description and URL.
    const uuid = node.uuid;
    const response = await fetch(`/api/elements/${uuid}`);
    const extra = document.getElementById("panel-extra");
    if (!response.ok || selected !== uuid || !extra) return;
    const el = await response.json();
    extra.innerHTML =
      (el.url ? `<p class="break"><a href="${esc(el.url)}" rel="noreferrer noopener" target="_blank">${esc(el.url)}</a></p>` : "") +
      (el.description ? `<p class="pre">${esc(el.description)}</p>` : "");
  }

  function visibleData() {
    let nodes = data.nodes.filter((n) => n.uuid === center || !hidden.has(n.type));
    let ids = new Set(nodes.map((n) => n.uuid));
    const edges = data.edges.filter((e) => ids.has(e.source) && ids.has(e.target));
    // Drop nodes left with no visible connection (they were reached through
    // a hidden type).
    if (isProjectGraph()) return { nodes: nodes.map((n) => ({ ...n })), edges: edges.map((e) => ({ ...e })) };
    const linked = new Set([center]);
    edges.forEach((e) => {
      linked.add(e.source);
      linked.add(e.target);
    });
    nodes = nodes.filter((n) => linked.has(n.uuid));
    return {
      nodes: nodes.map((n) => ({ ...n })),
      edges: edges.map((e) => ({ ...e })),
    };
  }

  function draw() {
    if (!data) return;
    if (simulation) simulation.stop();
    svg.selectAll("*").remove();
    const { nodes, edges } = visibleData();
    visible = { nodes, edges };
    const rect = svg.node().getBoundingClientRect();
    const width = rect.width || 800;
    const height = rect.height || 600;
    svg.attr("viewBox", [-width / 2, -height / 2, width, height]);

    svg
      .append("defs")
      .append("marker")
      .attr("id", "arrow")
      .attr("viewBox", "0 -4 8 8")
      .attr("refX", 18)
      .attr("markerWidth", 7)
      .attr("markerHeight", 7)
      .attr("orient", "auto")
      .append("path")
      .attr("d", "M0,-4L8,0L0,4")
      .attr("class", "arrowhead");

    const root = svg.append("g");
    svg.call(
      d3
        .zoom()
        .scaleExtent([0.2, 4])
        .on("zoom", (e) => root.attr("transform", e.transform))
    ).on("dblclick.zoom", null); // double-click recenters instead

    const link = root
      .append("g")
      .selectAll("g")
      .data(edges)
      .join("g")
      .attr("class", (d) => "edge" + (d.uuid ? " is-relationship" : ""));
    // Undirected relationships (married_to, sibling_of...) get no arrowhead.
    link.append("line").attr("marker-end", (d) => (d.undirected ? null : "url(#arrow)"));
    // Wide transparent line: an easier target than the 1.5px stroke.
    link.append("line").attr("class", "hit");
    link.append("text").text((d) => d.kind.replaceAll("_", " "));
    link.append("title").text((d) => (d.uuid ? `${d.kind} (open relationship)` : d.kind));
    link.filter((d) => d.uuid).on("click", (e, d) => (window.location = `${prefix}/relationships/${d.uuid}`));

    const node = root
      .append("g")
      .selectAll("g")
      .data(nodes)
      .join("g")
      .attr("class", (d) => `node type-${d.type}` + (d.uuid === center ? " is-center" : "") + (d.uuid === selected ? " is-selected" : ""))
      .attr("tabindex", 0)
      .attr("role", "button")
      .attr("aria-label", (d) => `${cfg.labels[d.type] || d.type} ${nameOf(d)}`);
    node.append("circle").attr("r", (d) => (d.uuid === center ? 13 : 8));
    node
      .append("text")
      .attr("x", (d) => (d.uuid === center ? 17 : 12))
      .attr("y", 4)
      .text((d) => nameOf(d));
    node.append("title").text((d) => `${cfg.labels[d.type] || d.type}: ${nameOf(d)}`);
    // Click selects (d3-drag swallows the click after a real drag), double-click
    // recenters. Keyboard: focus selects, Enter recenters.
    node.on("click", (e, d) => showPanel(d));
    node.on("dblclick", (e, d) => {
      e.stopPropagation();
      if (d.uuid !== center) load(d.uuid, true);
    });
    node.on("focus", (e, d) => showPanel(d));
    node.on("keydown", (e, d) => {
      if (e.key === "Enter" && d.uuid !== center) load(d.uuid, true);
    });

    simulation = d3
      .forceSimulation(nodes)
      .force("link", d3.forceLink(edges).id((d) => d.uuid).distance(110))
      .force("charge", d3.forceManyBody().strength(-350))
      .force("collide", d3.forceCollide(28))
      .force("x", d3.forceX().strength(0.04))
      .force("y", d3.forceY().strength(0.06));
    const c = nodes.find((n) => n.uuid === center);
    if (c) {
      c.fx = 0;
      c.fy = 0;
    }
    node.call(
      d3
        .drag()
        .on("start", (e, d) => {
          if (!e.active) simulation.alphaTarget(0.3).restart();
          d.fx = d.x;
          d.fy = d.y;
        })
        .on("drag", (e, d) => {
          d.fx = e.x;
          d.fy = e.y;
        })
        .on("end", (e, d) => {
          if (!e.active) simulation.alphaTarget(0);
          if (d.uuid !== center) {
            d.fx = null;
            d.fy = null;
          }
        })
    );
    simulation.on("tick", () => {
      link
        .selectAll("line")
        .attr("x1", (d) => d.source.x)
        .attr("y1", (d) => d.source.y)
        .attr("x2", (d) => d.target.x)
        .attr("y2", (d) => d.target.y);
      link
        .select("text")
        .attr("x", (d) => (d.source.x + d.target.x) / 2)
        .attr("y", (d) => (d.source.y + d.target.y) / 2 - 4);
      node.attr("transform", (d) => `translate(${d.x},${d.y})`);
    });

    const shown = nodes.find((n) => n.uuid === selected) || nodes.find((n) => n.uuid === center);
    if (shown) showPanel(shown);

    const hiddenCount = data.nodes.length - nodes.length;
    statusEl.textContent =
      `${nodes.length} nodes, ${edges.length} links` +
      (hiddenCount ? `, ${hiddenCount} hidden by the type filter` : "") +
      (data.truncated ? ". The graph was cut off at its size limit; lower the depth to see all of it." : ".");

    const byId = new Map(nodes.map((n) => [n.uuid, n]));
    tableEl.innerHTML =
      "<table class='library'><thead><tr><th>From</th><th>Link</th><th>To</th></tr></thead><tbody>" +
      edges
        .map((e) => {
          const s = byId.get(e.source.uuid || e.source);
          const t = byId.get(e.target.uuid || e.target);
          const kind = e.uuid ? `<a href="${prefix}/relationships/${e.uuid}">${esc(e.kind)}</a>` : esc(e.kind);
          return `<tr><td><a href="${urlFor(s)}">${esc(nameOf(s))}</a></td><td>${kind}</td><td><a href="${urlFor(t)}">${esc(nameOf(t))}</a></td></tr>`;
        })
        .join("") +
      "</tbody></table>";
  }

  history.replaceState({ center, depth, project }, "", pageUrl());
  load(center, false);
})();
