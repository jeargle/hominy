// Graph view: the neighbourhood of one element, drawn with d3-force.
// Data comes from GET /api/elements/<uuid>/graph?depth=N&project=P: a graph
// always stays inside one project. Centered on a project, it shows all of
// the project's members (the project itself isn't a node).
// Click a node to see its details, double-click it to center on it, drag to
// move it; click a relationship edge to open it.
// Redraws are incremental: nodes already on screen keep their positions, and
// only new nodes are laid out. "Fixed" layout pins every node once it has
// settled, so manual placements stay where they were dropped.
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

  // Element details (description, URL) for the side panel, fetched once per
  // element so re-selecting a node renders straight away.
  const details = new Map();
  async function fetchDetails(uuid) {
    if (!details.has(uuid)) {
      const response = await fetch(`/api/elements/${uuid}`);
      details.set(uuid, response.ok ? await response.json() : {});
    }
    return details.get(uuid);
  }

  let panelFor = null; // uuid of the node the panel currently shows

  // Show a node in the side panel. Pressing a node fires both focus and
  // click, so a second call for the node already shown does nothing unless
  // `refresh` is set (after a redraw, when its connections may change). The
  // panel is rendered once, after the details arrive, so it never shows a
  // half-filled state.
  async function showPanel(node, refresh = false) {
    if (!refresh && node.uuid === selected && panelFor === node.uuid) return;
    selected = node.uuid;
    svg.selectAll(".node").classed("is-selected", (d) => d.uuid === selected);
    const el = await fetchDetails(node.uuid);
    if (selected !== node.uuid) return; // another node was picked meanwhile
    panelFor = node.uuid;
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
      (el.url ? `<p class="break"><a href="${esc(el.url)}" rel="noreferrer noopener" target="_blank">${esc(el.url)}</a></p>` : "") +
      (el.description ? `<p class="pre">${esc(el.description)}</p>` : "") +
      `<p><a class="button" href="${urlFor(node)}">Open details</a>` +
      (isCenter ? "" : ` <button type="button" id="recenter">Center here</button>`) +
      `</p>` +
      (links.length ? `<h3>Connections shown</h3><ul class="plain">${links.join("")}</ul>` : "") +
      `<p class="muted">Click a node to see it here, double-click to center on it, drag to move it. Click a labelled line to open that relationship.</p>`;
    panel.scrollTop = 0;
    const btn = document.getElementById("recenter");
    if (btn) btn.addEventListener("click", () => load(node.uuid, true));
    panel.querySelectorAll("[data-select]").forEach((a) =>
      a.addEventListener("click", (e) => {
        e.preventDefault();
        const n = byId.get(a.dataset.select);
        if (n) showPanel(n);
      })
    );
  }

  // Node objects live across redraws, keyed by uuid, so a node keeps its
  // position (and pin) when the graph is filtered, deepened or recentered.
  const nodeCache = new Map();

  function visibleData() {
    let nodes = data.nodes.filter((n) => n.uuid === center || !hidden.has(n.type));
    let ids = new Set(nodes.map((n) => n.uuid));
    const edges = data.edges.filter((e) => ids.has(e.source) && ids.has(e.target));
    // Drop nodes left with no visible connection (they were reached through
    // a hidden type).
    if (!isProjectGraph()) {
      const linked = new Set([center]);
      edges.forEach((e) => {
        linked.add(e.source);
        linked.add(e.target);
      });
      nodes = nodes.filter((n) => linked.has(n.uuid));
    }
    return {
      nodes: nodes.map((n) => {
        const cached = nodeCache.get(n.uuid);
        if (cached) return Object.assign(cached, n);
        const fresh = { ...n, isNew: true };
        nodeCache.set(n.uuid, fresh);
        return fresh;
      }),
      // Labels of edges between the same two nodes are stacked, not piled up.
      edges: window.hominyGraphLabels.stackEdgeLabels(edges.map((e) => ({ ...e }))),
    };
  }

  // --- Layout settings, kept between visits ---------------------------------
  const LAYOUT_KEY = "hominy.graph.layout";
  const SPACING_KEY = "hominy.graph.spacing";
  const LABELS_KEY = "hominy.graph.edgeLabels";
  const layoutEl = document.getElementById("graph-layout");
  const spacingEl = document.getElementById("graph-spacing");
  const labelsEl = document.getElementById("graph-edge-labels");
  let layout = localStorage.getItem(LAYOUT_KEY) === "fixed" ? "fixed" : "force";
  let spacing = +localStorage.getItem(SPACING_KEY) || 1;
  const isFixed = () => layout === "fixed";

  layoutEl.value = layout;
  layoutEl.addEventListener("change", () => {
    layout = layoutEl.value;
    localStorage.setItem(LAYOUT_KEY, layout);
    if (isFixed()) {
      // Freeze everything where it is now.
      simulation.stop();
      visible.nodes.forEach(pin);
    } else {
      visible.nodes.forEach((d) => {
        if (d.uuid !== center) unpin(d);
      });
      simulation.alpha(0.3).restart();
    }
  });
  spacingEl.value = spacing;
  spacingEl.addEventListener("input", () => {
    spacing = +spacingEl.value;
    localStorage.setItem(SPACING_KEY, spacing);
    applyForces();
    // In fixed mode only unpinned (new or dragged-free) nodes move.
    simulation.alpha(0.3).restart();
  });
  const showEdgeLabels = () => svg.classed("hide-edge-labels", !labelsEl.checked);
  labelsEl.checked = localStorage.getItem(LABELS_KEY) !== "off";
  labelsEl.addEventListener("change", () => {
    localStorage.setItem(LABELS_KEY, labelsEl.checked ? "on" : "off");
    showEdgeLabels();
  });
  showEdgeLabels();

  function pin(d) {
    d.fx = d.x;
    d.fy = d.y;
  }
  function unpin(d) {
    d.fx = null;
    d.fy = null;
  }

  // --- The SVG skeleton, built once; draw() only adds and removes elements ---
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
  const edgeLayer = root.append("g").attr("class", "edges");
  const nodeLayer = root.append("g").attr("class", "nodes");
  svg.call(
    d3
      .zoom()
      .scaleExtent([0.2, 4])
      .on("zoom", (e) => root.attr("transform", e.transform))
  ).on("dblclick.zoom", null); // double-click recenters instead
  let link = edgeLayer.selectAll("g.edge");
  let node = nodeLayer.selectAll("g.node");

  const simulation = d3
    .forceSimulation()
    .force("link", d3.forceLink().id((d) => d.uuid))
    .force("charge", d3.forceManyBody())
    .force("collide", d3.forceCollide(28))
    .force("x", d3.forceX().strength(0.04))
    .force("y", d3.forceY().strength(0.06))
    .stop();
  function applyForces() {
    // Spacing stretches the links and the repulsion together.
    simulation.force("link").distance(110 * spacing);
    simulation.force("charge").strength(-350 * spacing);
    simulation.force("x").strength(0.04 / spacing);
    simulation.force("y").strength(0.06 / spacing);
  }
  applyForces();
  simulation.on("tick", ticked);
  // Fixed layout: once the new nodes have settled, they join the fixed set.
  simulation.on("end", () => {
    if (isFixed()) visible.nodes.forEach(pin);
  });

  function ticked() {
    link
      .selectAll("line")
      .attr("x1", (d) => d.source.x)
      .attr("y1", (d) => d.source.y)
      .attr("x2", (d) => d.target.x)
      .attr("y2", (d) => d.target.y);
    link
      .select("text")
      .attr("x", (d) => (d.source.x + d.target.x) / 2)
      .attr("y", (d) => (d.source.y + d.target.y) / 2 - 4 + d.labelOffset);
    node.attr("transform", (d) => `translate(${d.x},${d.y})`);
  }

  const drag = d3
    .drag()
    .on("start", (e, d) => {
      if (!e.active) simulation.alphaTarget(0.3).restart();
      pin(d);
    })
    .on("drag", (e, d) => {
      d.fx = e.x;
      d.fy = e.y;
    })
    .on("end", (e, d) => {
      if (!e.active) simulation.alphaTarget(0);
      // Fixed layout keeps the node where it was dropped; force layout lets
      // it go again (the center always stays pinned).
      if (!isFixed() && d.uuid !== center) unpin(d);
    });

  // Shift every known node so the center sits at the origin, keeping the
  // layout the user sees (and has arranged) when the center changes.
  function moveCenterToOrigin() {
    const c = nodeCache.get(center);
    if (!c || c.x === undefined) return;
    const dx = c.x;
    const dy = c.y;
    if (!dx && !dy) return;
    nodeCache.forEach((d) => {
      if (d.x === undefined) return;
      d.x -= dx;
      d.y -= dy;
      if (d.fx != null) d.fx -= dx;
      if (d.fy != null) d.fy -= dy;
    });
  }

  function draw() {
    if (!data) return;
    moveCenterToOrigin();
    const { nodes, edges } = visibleData();
    visible = { nodes, edges };
    const rect = svg.node().getBoundingClientRect();
    const width = rect.width || 800;
    const height = rect.height || 600;
    svg.attr("viewBox", [-width / 2, -height / 2, width, height]);

    // Start new nodes next to a neighbour that's already placed, so they
    // grow out of the graph instead of flying in from the middle.
    const byId = new Map(nodes.map((n) => [n.uuid, n]));
    const added = nodes.filter((n) => n.isNew);
    added.forEach((n) => {
      delete n.isNew;
      if (n.uuid === center) return;
      const e = edges.find(
        (e) =>
          (e.source === n.uuid && byId.get(e.target).x !== undefined) ||
          (e.target === n.uuid && byId.get(e.source).x !== undefined)
      );
      if (!e) return;
      const near = byId.get(e.source === n.uuid ? e.target : e.source);
      n.x = near.x + (Math.random() - 0.5) * 40;
      n.y = near.y + (Math.random() - 0.5) * 40;
    });
    // Center: pinned at the origin. In force layout only the center is
    // pinned; in fixed layout everything already placed stays put.
    nodes.forEach((d) => {
      if (d.uuid === center) {
        d.fx = 0;
        d.fy = 0;
      } else if (!isFixed() && d.fx != null) {
        unpin(d); // e.g. the old center
      }
    });

    link = link
      .data(edges, (d) => d.uuid || `${d.source}|${d.kind}|${d.target}`)
      .join((enter) => {
        const g = enter.append("g");
        // Undirected relationships (married_to, sibling_of...) get no arrowhead.
        g.append("line").attr("marker-end", (d) => (d.undirected ? null : "url(#arrow)"));
        // Wide transparent line: an easier target than the 1.5px stroke.
        g.append("line").attr("class", "hit");
        g.append("text").text((d) => d.kind.replaceAll("_", " "));
        g.append("title").text((d) => (d.uuid ? `${d.kind} (open relationship)` : d.kind));
        g.filter((d) => d.uuid).on("click", (e, d) => (window.location = `${prefix}/relationships/${d.uuid}`));
        return g;
      })
      .attr("class", (d) => "edge" + (d.uuid ? " is-relationship" : ""));

    node = node
      .data(nodes, (d) => d.uuid)
      .join((enter) => {
        const g = enter
          .append("g")
          .attr("tabindex", 0)
          .attr("role", "button");
        g.append("circle");
        g.append("text").attr("y", 4);
        g.append("title");
        // Click selects (d3-drag swallows the click after a real drag),
        // double-click recenters. Keyboard: focus selects, Enter recenters.
        g.on("click", (e, d) => showPanel(d));
        g.on("dblclick", (e, d) => {
          e.stopPropagation();
          if (d.uuid !== center) load(d.uuid, true);
        });
        g.on("focus", (e, d) => showPanel(d));
        g.on("keydown", (e, d) => {
          if (e.key === "Enter" && d.uuid !== center) load(d.uuid, true);
        });
        g.call(drag);
        return g;
      })
      .attr("class", (d) => `node type-${d.type}` + (d.uuid === center ? " is-center" : "") + (d.uuid === selected ? " is-selected" : ""))
      .attr("aria-label", (d) => `${cfg.labels[d.type] || d.type} ${nameOf(d)}`);
    node.select("circle").attr("r", (d) => (d.uuid === center ? 13 : 8));
    node
      .select("text")
      .attr("x", (d) => (d.uuid === center ? 17 : 12))
      .text((d) => nameOf(d));
    node.select("title").text((d) => `${cfg.labels[d.type] || d.type}: ${nameOf(d)}`);

    simulation.nodes(nodes);
    simulation.force("link").links(edges);
    ticked();
    // Fixed layout with nothing new: nothing needs to move.
    const free = nodes.some((d) => d.fx == null);
    if (free) simulation.alpha(added.length ? 0.8 : 0.3).restart();
    else simulation.stop();

    const shown = nodes.find((n) => n.uuid === selected) || nodes.find((n) => n.uuid === center);
    if (shown) showPanel(shown, true);

    const hiddenCount = data.nodes.length - nodes.length;
    statusEl.textContent =
      `${nodes.length} nodes, ${edges.length} links` +
      (hiddenCount ? `, ${hiddenCount} hidden by the type filter` : "") +
      (data.truncated ? ". The graph was cut off at its size limit; lower the depth to see all of it." : ".");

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
