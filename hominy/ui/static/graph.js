// Graph view: the neighbourhood of one element, drawn with d3-force.
// Data comes from GET /api/elements/<uuid>/graph?depth=N.
// Click a node to center on it; click a relationship edge to open it.
(function () {
  "use strict";
  const cfg = window.HOMINY_GRAPH;
  const svg = d3.select("#graph");
  const panel = document.getElementById("graph-panel");
  const statusEl = document.getElementById("graph-status");
  const tableEl = document.getElementById("graph-table");
  const titleEl = document.getElementById("graph-title");
  const depthEl = document.getElementById("graph-depth");
  const toggles = document.querySelectorAll("#type-toggles input[type=checkbox]");

  const HIDDEN_KEY = "hominy.graph.hidden";
  let hidden = new Set(JSON.parse(localStorage.getItem(HIDDEN_KEY) || "[]"));
  let center = cfg.center;
  let depth = cfg.depth;
  let data = null;
  let simulation = null;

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
  window.addEventListener("popstate", (e) => {
    if (e.state && e.state.center) {
      depth = e.state.depth;
      depthEl.value = depth;
      load(e.state.center, false);
    }
  });

  const urlFor = (node) =>
    cfg.plurals[node.type] ? `/${cfg.plurals[node.type]}/${node.uuid}` : `/elements/${node.uuid}`;
  const nameOf = (node) => node.name || `${cfg.labels[node.type] || node.type} ${node.uuid.slice(0, 8)}`;
  const esc = (s) =>
    String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  async function load(uuid, push) {
    statusEl.textContent = "Loading...";
    const response = await fetch(`/api/elements/${uuid}/graph?depth=${depth}`);
    if (!response.ok) {
      statusEl.textContent = `Couldn't load the graph (${response.status}).`;
      return;
    }
    data = await response.json();
    center = data.center;
    const c = data.nodes.find((n) => n.uuid === center);
    if (c) {
      titleEl.textContent = nameOf(c);
      titleEl.href = urlFor(c);
      document.title = `Graph: ${nameOf(c)} · hominy`;
      showPanel(c);
    }
    if (push) history.pushState({ center, depth }, "", `/graph/${center}?depth=${depth}`);
    draw();
  }

  function showPanel(node) {
    const label = cfg.labels[node.type] || node.type;
    const isCenter = node.uuid === center;
    panel.innerHTML =
      `<p><span class="dot type-${esc(node.type)}"></span>${esc(label)}</p>` +
      `<h2>${esc(nameOf(node))}</h2>` +
      `<p><a class="button" href="${urlFor(node)}">Open details</a></p>` +
      (isCenter ? "" : `<p><button type="button" id="recenter">Center here</button></p>`) +
      `<p class="muted">Click a node to center on it. Click a labelled line to open that relationship.</p>`;
    const btn = document.getElementById("recenter");
    if (btn) btn.addEventListener("click", () => load(node.uuid, true));
  }

  function visibleData() {
    let nodes = data.nodes.filter((n) => n.uuid === center || !hidden.has(n.type));
    let ids = new Set(nodes.map((n) => n.uuid));
    const edges = data.edges.filter((e) => ids.has(e.source) && ids.has(e.target));
    // Drop nodes left with no visible connection (they were reached through
    // a hidden type).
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
    );

    const link = root
      .append("g")
      .selectAll("g")
      .data(edges)
      .join("g")
      .attr("class", (d) => "edge" + (d.uuid ? " is-relationship" : ""));
    link.append("line").attr("marker-end", "url(#arrow)");
    // Wide transparent line: an easier target than the 1.5px stroke.
    link.append("line").attr("class", "hit");
    link.append("text").text((d) => d.kind.replaceAll("_", " "));
    link.append("title").text((d) => (d.uuid ? `${d.kind} (open relationship)` : d.kind));
    link.filter((d) => d.uuid).on("click", (e, d) => (window.location = `/relationships/${d.uuid}`));

    const node = root
      .append("g")
      .selectAll("g")
      .data(nodes)
      .join("g")
      .attr("class", (d) => `node type-${d.type}` + (d.uuid === center ? " is-center" : ""))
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
    node.on("click", (e, d) => {
      if (d.uuid === center) showPanel(d);
      else load(d.uuid, true);
    });
    node.on("keydown", (e, d) => {
      if (e.key === "Enter") load(d.uuid, true);
    });
    node.on("mouseenter focus", (e, d) => showPanel(d));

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
          const kind = e.uuid ? `<a href="/relationships/${e.uuid}">${esc(e.kind)}</a>` : esc(e.kind);
          return `<tr><td><a href="${urlFor(s)}">${esc(nameOf(s))}</a></td><td>${kind}</td><td><a href="${urlFor(t)}">${esc(nameOf(t))}</a></td></tr>`;
        })
        .join("") +
      "</tbody></table>";
  }

  history.replaceState({ center, depth }, "", `/graph/${center}?depth=${depth}`);
  load(center, false);
})();
