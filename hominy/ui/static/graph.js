// Graph view: the neighbourhood of one element, drawn with d3-force.
// Data comes from GET /api/elements/<uuid>/graph?depth=N&project=P: a graph
// always stays inside one project. Centered on a project, it shows all of
// the project's members (the project itself isn't a node).
// Click a node to see its details, double-click it to center on it, drag to
// move it; click a relationship edge to open it.
// Shift-click nodes, or shift-drag a rectangle over them, to select several:
// dragging one of them moves them all (#94).
// Redraws are incremental: nodes already on screen keep their positions, and
// only new nodes are laid out. "Fixed" layout pins every node once it has
// settled, so manual placements stay where they were dropped.
// Saved views (#55): the center, depth, filters, layout settings and node
// positions can be saved under a name in the project, and applied again.
// Applying one fetches the graph afresh, so nodes added since it was saved
// are shown too, placed by the simulation. Once a view is applied it stays
// the active one; any change marks it as changed, ready to be updated.
// Nodes are entities and accounts are edges (#39, #89); the type and link
// filters are applied by the server, so changing one fetches the graph again.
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
  const typeBoxes = document.querySelectorAll("#type-toggles input[type=checkbox]");
  const classBoxes = document.querySelectorAll("#edge-toggles input[data-class]");
  const kindBoxes = document.querySelectorAll("#edge-toggles input[data-kind]");

  // Hidden node types, relationship classes and kinds, kept between visits.
  const FILTERS_KEY = "hominy.graph.filters";
  const OLD_HIDDEN_KEY = "hominy.graph.hidden"; // node types only, before #89
  function storedFilters() {
    const saved = JSON.parse(localStorage.getItem(FILTERS_KEY) || "null");
    if (saved) return saved;
    return { types: JSON.parse(localStorage.getItem(OLD_HIDDEN_KEY) || "[]"), classes: [], kinds: [] };
  }
  let filters = toFilters(storedFilters());
  function toFilters(f) {
    return { types: new Set(f.types || []), classes: new Set(f.classes || []), kinds: new Set(f.kinds || []) };
  }
  let center = cfg.center;
  let depth = cfg.depth;
  let project = cfg.project; // uuid of the project the graph is in
  const isProjectGraph = () => center === project;
  let data = null;
  let selected = null; // uuid of the node shown in the side panel; null for a group
  // The uuids the user has selected (#94). Empty after a load: the center is
  // shown then, but it only joins a group if the user picks it.
  let selection = new Set();
  let visible = { nodes: [], edges: [] };
  let activeView = null; // the saved view last applied or saved (#55)
  let viewDirty = false; // changed since then
  // Nodes of a view just applied: held where they were saved while any new
  // nodes settle around them, then (in force layout) let go again.
  let viewPinned = new Set();

  function showFilters() {
    typeBoxes.forEach((box) => (box.checked = !filters.types.has(box.value)));
    classBoxes.forEach((box) => {
      box.checked = !filters.classes.has(box.dataset.class);
      box.closest(".edge-group").classList.toggle("is-off", !box.checked);
    });
    kindBoxes.forEach((box) => (box.checked = !filters.kinds.has(box.dataset.kind)));
  }
  function filterChanged() {
    localStorage.setItem(
      FILTERS_KEY,
      JSON.stringify({ types: [...filters.types], classes: [...filters.classes], kinds: [...filters.kinds] })
    );
    showFilters();
    markDirty();
    load(center, false);
  }
  const toggle = (set, value, on) => (on ? set.delete(value) : set.add(value));
  typeBoxes.forEach((box) =>
    box.addEventListener("change", () => {
      toggle(filters.types, box.value, box.checked);
      filterChanged();
    })
  );
  classBoxes.forEach((box) =>
    box.addEventListener("change", () => {
      toggle(filters.classes, box.dataset.class, box.checked);
      filterChanged();
    })
  );
  kindBoxes.forEach((box) =>
    box.addEventListener("change", () => {
      // A kind can be in two classes: its boxes go together.
      toggle(filters.kinds, box.dataset.kind, box.checked);
      filterChanged();
    })
  );
  // One open kind list at a time; a click elsewhere closes it.
  document.addEventListener("click", (e) => {
    document.querySelectorAll("#edge-toggles details[open]").forEach((d) => {
      if (!d.contains(e.target)) d.open = false;
    });
  });
  showFilters();
  // The query string for the filters, as GET .../graph takes them.
  function filterQuery() {
    const shown = cfg.types.filter((t) => !filters.types.has(t));
    return (
      `&types=${shown.join(",")}` +
      (filters.classes.size ? `&hide_classes=${encodeURIComponent([...filters.classes].join(","))}` : "") +
      (filters.kinds.size ? `&hide_kinds=${encodeURIComponent([...filters.kinds].join(","))}` : "")
    );
  }
  depthEl.addEventListener("change", () => {
    depth = +depthEl.value;
    markDirty();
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
      // Views belong to a project, so switching projects leaves the view.
      setActiveView(null);
      load(center, true).then(loadViews);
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
    `${prefix}/graph/${center}?depth=${depth}` +
    (project && !prefix ? `&project=${project}` : "") +
    (activeView && !viewDirty ? `&view=${activeView.uuid}` : "");

  const urlFor = (node) =>
    cfg.plurals[node.type] ? `${prefix}/${cfg.plurals[node.type]}/${node.uuid}` : `${prefix}/elements/${node.uuid}`;
  const nameOf = (node) =>
    node.name || (node.type === "unknown" ? "?" : `${cfg.labels[node.type] || node.type} ${node.uuid.slice(0, 8)}`);
  const esc = (s) =>
    String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

  async function load(uuid, push) {
    statusEl.textContent = "Loading...";
    const scope = project && uuid !== project ? `&project=${project}` : "";
    const response = await fetch(`/api/elements/${uuid}/graph?depth=${depth}${scope}${filterQuery()}`);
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
    selection = new Set();
    if (push) history.pushState({ center, depth, project }, "", pageUrl());
    draw();
  }

  // Element details (description, URL) and metadata (identifiers, accounts
  // and data files, which aren't nodes: #90) for the side panel, fetched
  // once per element and project so re-selecting a node renders straight away.
  const details = new Map();
  async function fetchDetails(uuid) {
    const key = `${uuid}|${project || ""}`;
    if (!details.has(key)) {
      const scope = project ? `?project=${project}` : "";
      const [el, meta] = await Promise.all([
        fetch(`/api/elements/${uuid}`),
        fetch(`/api/elements/${uuid}/metadata${scope}`),
      ]);
      const found = el.ok ? await el.json() : {};
      found.metadata = meta.ok ? await meta.json() : null;
      details.set(key, found);
    }
    return details.get(key);
  }

  // The panel's identifiers, accounts and data files.
  function metadataHtml(meta) {
    if (!meta) return "";
    const kindOf = (k) => `<span class="kind">${esc(k.replaceAll("_", " "))}</span>`;
    const ids = meta.identifiers.map(
      (i) =>
        `<li><span class="dot type-identifier"></span><a href="${prefix}/identifiers/${i.uuid}">${esc(i.value)}</a> ` +
        `<span class="muted">${esc(i.kind)}</span>` +
        (i.relationship_kind !== "uses" ? ` ${kindOf(i.relationship_kind)}` : "") +
        (i.same_value
          ? ` <a class="same-value-flag" href="${prefix}/identifiers/${i.uuid}#same-value">${i.same_value} other${i.same_value > 1 ? "s have" : " has"} this value</a>`
          : "") +
        `</li>`
    );
    const accounts = meta.accounts.map(
      (a) =>
        `<li><span class="dot type-account"></span><a href="${prefix}/accounts/${a.uuid}">${esc(a.username || a.name || "account")}</a>` +
        (a.platform
          ? ` <span class="muted">on</span> <a href="${urlFor(a.platform)}">${esc(nameOf(a.platform))}</a>`
          : ` <span class="muted">(platform not known)</span>`) +
        (a.via !== "owner" ? ` ${kindOf(a.via)}` : "") +
        `</li>`
    );
    const files = meta.datafiles.map(
      (d) =>
        `<li><span class="dot type-datafile"></span><a href="${prefix}/datafiles/${d.uuid}">${esc(d.name || d.path || "data file")}</a></li>`
    );
    const section = (title, items) => (items.length ? `<h3>${title}</h3><ul class="plain">${items.join("")}</ul>` : "");
    return section("Identifiers", ids) + section("Accounts", accounts) + section("Data files", files);
  }

  let panelFor = null; // uuid of the node the panel currently shows
  const HELP =
    `<p class="muted">Click a node to see it here, double-click to center on it, drag to move it. ` +
    `Shift-click nodes, or shift-drag a box around them, to select several and move them together. ` +
    `Click a labelled line to open that relationship or account.</p>`;

  // Ring the given nodes, or the one in the panel if there are none.
  function highlight(uuids) {
    svg.selectAll(".node").classed("is-selected", (d) => (uuids.size ? uuids.has(d.uuid) : d.uuid === selected));
  }

  // Select exactly these nodes: one shows its details, several are listed,
  // and none goes back to showing the center.
  function select(uuids) {
    selection = new Set(uuids);
    if (selection.size > 1) return showGroup();
    const uuid = selection.size ? [...selection][0] : center;
    const d = visible.nodes.find((n) => n.uuid === uuid);
    if (d) showPanel(d);
    else showHelp();
  }

  function clearPanel(html) {
    selected = null; // also drops any details still being fetched
    panelFor = null;
    panel.innerHTML = html;
    panel.scrollTop = 0;
    highlight(selection);
  }
  const showHelp = () => clearPanel(HELP);

  function showGroup() {
    const nodes = visible.nodes
      .filter((n) => selection.has(n.uuid))
      .sort((a, b) => nameOf(a).localeCompare(nameOf(b)));
    clearPanel(
      `<h2>${nodes.length} nodes selected</h2><ul class="plain">` +
        nodes
          .map(
            (n) =>
              `<li><span class="dot type-${esc(n.type)}"></span><a href="#" data-select="${n.uuid}">${esc(nameOf(n))}</a></li>`
          )
          .join("") +
        `</ul><p class="muted">Drag one of these nodes to move them all. Shift-click a node to add or remove it; click one to select only that node.</p>`
    );
    linkPanelNodes();
  }

  // Names in the panel select their node.
  function linkPanelNodes() {
    panel.querySelectorAll("[data-select]").forEach((a) =>
      a.addEventListener("click", (e) => {
        e.preventDefault();
        select([a.dataset.select]);
      })
    );
  }

  // Show a node in the side panel. A keyboard focus and a click can both ask
  // for the same node, so a second call for the node already shown does
  // nothing unless `refresh` is set (after a redraw, when its connections may
  // change). The panel is rendered once, after the details arrive, so it never shows a
  // half-filled state.
  async function showPanel(node, refresh = false) {
    if (!refresh && node.uuid === selected && panelFor === node.uuid) return;
    selected = node.uuid;
    highlight(selection);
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
          ? `<li>${arrow} <span class="kind">${esc(e.label || e.kind)}</span> ` +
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
      metadataHtml(el.metadata) +
      (links.length ? `<h3>Connections shown</h3><ul class="plain">${links.join("")}</ul>` : "") +
      HELP;
    panel.scrollTop = 0;
    const btn = document.getElementById("recenter");
    if (btn) btn.addEventListener("click", () => recenter(node.uuid));
    linkPanelNodes();
  }

  // Node objects live across redraws, keyed by uuid, so a node keeps its
  // position (and pin) when the graph is filtered, deepened or recentered.
  const nodeCache = new Map();

  // The server has already filtered the graph (#89).
  function visibleData() {
    const nodes = data.nodes;
    const edges = data.edges;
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
    viewPinned = new Set();
    localStorage.setItem(LAYOUT_KEY, layout);
    markDirty();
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
    markDirty();
    applyForces();
    // In fixed mode only unpinned (new or dragged-free) nodes move.
    simulation.alpha(0.3).restart();
  });
  const showEdgeLabels = () => svg.classed("hide-edge-labels", !labelsEl.checked);
  labelsEl.checked = localStorage.getItem(LABELS_KEY) !== "off";
  labelsEl.addEventListener("change", () => {
    localStorage.setItem(LABELS_KEY, labelsEl.checked ? "on" : "off");
    markDirty();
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
  const lassoBox = root.append("rect").attr("class", "lasso").attr("visibility", "hidden");
  svg.call(
    d3
      .zoom()
      // d3's default, but shift-dragging draws the lasso instead of panning.
      .filter((e) => e.type === "wheel" || (!e.ctrlKey && !e.button && !e.shiftKey))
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
    releaseViewPins();
  });
  function releaseViewPins() {
    if (!isFixed()) {
      viewPinned.forEach((uuid) => {
        const d = nodeCache.get(uuid);
        if (d && uuid !== center) unpin(d);
      });
    }
    viewPinned = new Set();
  }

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

  // Dragging a selected node moves the whole selection (#94); any other node
  // moves alone, and becomes the selection. Movement under CLICK_DISTANCE
  // pixels is a click, so an unsteady click moves nothing.
  const CLICK_DISTANCE = 4;
  const drag = d3
    .drag()
    .filter((e) => !e.ctrlKey && !e.button && !e.shiftKey)
    .clickDistance(CLICK_DISTANCE)
    .on("start", (e, d) => {
      if (!e.active) simulation.alphaTarget(0.3).restart();
      const nodes = selection.has(d.uuid) ? visible.nodes.filter((n) => selection.has(n.uuid)) : [d];
      nodes.forEach(pin);
      const from = nodes.map((n) => ({ n, x: n.fx, y: n.fy }));
      const { x, y } = e;
      let moved = false;
      e.on("drag", (e) => {
        const dx = e.x - x;
        const dy = e.y - y;
        if (!moved) {
          if (Math.hypot(dx, dy) * d3.zoomTransform(svg.node()).k <= CLICK_DISTANCE) return;
          moved = true;
          if (!selection.has(d.uuid)) select([d.uuid]);
        }
        from.forEach((f) => {
          f.n.fx = f.x + dx;
          f.n.fy = f.y + dy;
        });
      }).on("end", (e) => {
        if (!e.active) simulation.alphaTarget(0);
        if (moved) markDirty();
        // Fixed layout keeps the nodes where they were dropped; force layout
        // lets them go again (the center always stays pinned).
        if (!isFixed()) nodes.forEach((n) => n.uuid !== center && unpin(n));
      });
    });

  // Shift-drag from anywhere but a node: a rectangle that adds the nodes in
  // it to the selection. Its corners are in graph coordinates, so zooming and
  // panning need no conversion.
  const { toggled, rectBetween, nodesInRect } = window.hominyGraphSelection;
  svg.call(
    d3
      .drag()
      .container(() => root.node())
      .filter((e) => e.shiftKey && !e.ctrlKey && !e.button && !e.target.closest(".node"))
      .on("start", (e) => {
        const corner = { x: e.x, y: e.y };
        let union = selection;
        e.on("drag", (e) => {
          const rect = rectBetween(corner, e);
          for (const k in rect) lassoBox.attr(k, rect[k]);
          lassoBox.attr("visibility", null);
          union = new Set([...selection, ...nodesInRect(visible.nodes, rect).map((n) => n.uuid)]);
          highlight(union);
        }).on("end", () => {
          lassoBox.attr("visibility", "hidden");
          if (union.size > selection.size) select(union);
          else highlight(selection);
        });
      })
  );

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
      } else if (!isFixed() && d.fx != null && !viewPinned.has(d.uuid)) {
        unpin(d); // e.g. the old center
      }
    });

    link = link
      .data(edges, edgeKey)
      .join((enter) => {
        const g = enter.append("g");
        // Undirected relationships (married_to, sibling_of...) get no arrowhead.
        g.append("line").attr("marker-end", (d) => (d.undirected ? null : "url(#arrow)"));
        // Wide transparent line: an easier target than the 1.5px stroke.
        g.append("line").attr("class", "hit");
        g.append("text").text(edgeLabel);
        g.append("title").text((d) => (d.uuid ? `${edgeLabel(d)} (open ${d.element_type})` : edgeLabel(d)));
        g.filter((d) => d.uuid).on("click", (e, d) => {
          if (!e.shiftKey) window.location = edgeUrl(d); // shift is for selecting
        });
        return g;
      })
      .attr(
        "class",
        (d) => "edge" + (d.uuid ? " is-linked" : "") + (d.element_type === "account" ? " is-account" : "")
      );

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
        // shift-click adds or removes, double-click recenters. Keyboard:
        // focus selects, Enter recenters. Pressing the mouse focuses a node
        // too, which mustn't undo a group that's about to be dragged.
        g.on("click", (e, d) => select(e.shiftKey ? toggled(selection, d.uuid) : [d.uuid]));
        g.on("mousedown", (e) => {
          if (e.shiftKey) e.preventDefault(); // would select the page's text
        });
        g.on("dblclick", (e, d) => {
          e.stopPropagation();
          if (!e.shiftKey && d.uuid !== center) recenter(d.uuid);
        });
        g.on("focus", (e, d) => {
          if (e.currentTarget.matches(":focus-visible")) select([d.uuid]);
        });
        g.on("keydown", (e, d) => {
          if (e.key === "Enter" && d.uuid !== center) recenter(d.uuid);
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
    else {
      simulation.stop();
      releaseViewPins();
    }

    const shown = nodes.find((n) => n.uuid === selected) || nodes.find((n) => n.uuid === center);
    if (shown) showPanel(shown, true);
    else showHelp(); // a project graph: its center isn't a node

    statusEl.textContent =
      `${nodes.length} nodes, ${edges.length} links` +
      (data.truncated ? ". The graph was cut off at its size limit; lower the depth to see all of it." : ".");

    tableEl.innerHTML =
      "<table class='library'><thead><tr><th>From</th><th>Link</th><th>To</th></tr></thead><tbody>" +
      edges
        .map((e) => {
          const s = byId.get(e.source.uuid || e.source);
          const t = byId.get(e.target.uuid || e.target);
          const kind = e.uuid ? `<a href="${edgeUrl(e)}">${esc(edgeLabel(e))}</a>` : esc(edgeLabel(e));
          return `<tr><td><a href="${urlFor(s)}">${esc(nameOf(s))}</a></td><td>${kind}</td><td><a href="${urlFor(t)}">${esc(nameOf(t))}</a></td></tr>`;
        })
        .join("") +
      "</tbody></table>";
  }

  // Edges: a relationship, an account (owner to platform) or a direct link.
  const endId = (end) => (end && typeof end === "object" ? end.uuid : end);
  const edgeKey = (d) => `${d.uuid || ""}|${endId(d.source)}|${d.kind}|${endId(d.target)}`;
  const edgeLabel = (d) => d.label || d.kind.replaceAll("_", " ");
  const edgeUrl = (d) => `${prefix}/${d.element_type === "account" ? "accounts" : "relationships"}/${d.uuid}`;

  function recenter(uuid) {
    markDirty();
    load(uuid, true);
  }

  // --- Saved views (#55) -----------------------------------------------------
  const viewsEl = document.getElementById("graph-views");
  const viewSelect = document.getElementById("view-select");
  const viewState = document.getElementById("view-state");
  const viewButtons = {
    save: document.getElementById("view-save"),
    update: document.getElementById("view-update"),
    rename: document.getElementById("view-rename"),
    remove: document.getElementById("view-delete"),
  };
  const viewDialog = document.getElementById("view-dialog");
  const viewForm = document.getElementById("view-form");
  const viewName = document.getElementById("view-name");
  const viewError = document.getElementById("view-error");
  let views = [];
  let dialogMode = "create";

  const viewsUrl = () => `/api/projects/${project}/views`;

  function markDirty() {
    if (!activeView || viewDirty) return;
    viewDirty = true;
    showViewState();
  }

  function setActiveView(view) {
    activeView = view;
    viewDirty = false;
    showViewState();
  }

  function showViewState() {
    if (!viewsEl) return;
    viewSelect.value = activeView ? activeView.uuid : "";
    viewState.textContent = !activeView ? "" : viewDirty ? "Changed since it was saved." : "";
    viewState.classList.toggle("is-dirty", viewDirty);
    viewButtons.update.hidden = !activeView;
    viewButtons.update.disabled = !viewDirty;
    viewButtons.update.classList.toggle("primary", viewDirty);
    viewButtons.rename.hidden = !activeView;
    viewButtons.remove.hidden = !activeView;
    // The address names the view only while it's showing as saved.
    if (history.state) history.replaceState({ center, depth, project }, "", pageUrl());
  }

  async function loadViews() {
    if (!viewsEl) return;
    viewsEl.hidden = !project;
    if (!project) return;
    const response = await fetch(viewsUrl());
    views = response.ok ? await response.json() : [];
    viewSelect.replaceChildren(
      new Option("None", ""),
      ...views.map((v) => new Option(v.name, v.uuid))
    );
    showViewState();
  }

  // The graph as it's shown now, in the shape the views API takes.
  function snapshot() {
    const round = (v) => Math.round(v * 10) / 10;
    return {
      center_uuid: center,
      depth,
      settings: {
        hidden_types: [...filters.types],
        hidden_classes: [...filters.classes],
        hidden_kinds: [...filters.kinds],
        layout,
        spacing,
        edge_labels: labelsEl.checked,
      },
      nodes: visible.nodes
        .filter((n) => Number.isFinite(n.x) && Number.isFinite(n.y))
        .map((n) => ({ uuid: n.uuid, x: round(n.x), y: round(n.y), fixed: n.fx != null })),
      edges: visible.edges.map((e) => ({
        source: e.source.uuid || e.source,
        target: e.target.uuid || e.target,
        kind: e.kind,
        uuid: e.uuid || null,
      })),
    };
  }

  // Show a saved view: its settings, then the graph fetched afresh, with
  // saved nodes where they were and any new ones laid out around them.
  function applyView(view, push) {
    const s = view.settings;
    filters = toFilters({ types: s.hidden_types, classes: s.hidden_classes, kinds: s.hidden_kinds });
    showFilters();
    layout = s.layout;
    layoutEl.value = layout;
    spacing = s.spacing;
    spacingEl.value = spacing;
    applyForces();
    labelsEl.checked = s.edge_labels;
    showEdgeLabels();
    depth = view.depth;
    depthEl.value = depth;
    project = view.project_uuid;
    if (projectEl) projectEl.value = project;
    simulation.stop();
    nodeCache.clear();
    view.nodes.forEach((n) =>
      nodeCache.set(n.uuid, {
        uuid: n.uuid,
        x: n.x,
        y: n.y,
        fx: n.x,
        fy: n.y,
      })
    );
    viewPinned = new Set(view.nodes.map((n) => n.uuid));
    setActiveView(view);
    return load(view.center_uuid, push);
  }

  async function sendView(method, url, body) {
    const response = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (response.ok) return response.status === 204 ? null : response.json();
    let detail = `The server said ${response.status}.`;
    try {
      const err = await response.json();
      if (typeof err.detail === "string") detail = err.detail;
      else if (Array.isArray(err.detail)) detail = err.detail.map((d) => d.msg).join("; ");
    } catch (_) {
      // not JSON: keep the status
    }
    throw new Error(detail);
  }

  function openViewDialog(mode) {
    dialogMode = mode;
    document.getElementById("view-dialog-title").textContent = mode === "rename" ? "Rename view" : "Save as a new view";
    viewName.value = mode === "rename" ? activeView.name : "";
    viewError.hidden = true;
    viewDialog.showModal();
    viewName.focus();
  }

  if (viewsEl) {
    viewSelect.addEventListener("change", async () => {
      const uuid = viewSelect.value;
      if (!uuid) {
        setActiveView(null);
        return;
      }
      if (viewDirty && !confirm(`Discard the changes to "${activeView.name}"?`)) {
        viewSelect.value = activeView.uuid;
        return;
      }
      try {
        applyView(await sendView("GET", `${viewsUrl()}/${uuid}`), true);
      } catch (e) {
        statusEl.textContent = `Couldn't open that view: ${e.message}`;
        showViewState();
      }
    });
    viewButtons.save.addEventListener("click", () => openViewDialog("create"));
    viewButtons.rename.addEventListener("click", () => openViewDialog("rename"));
    viewButtons.update.addEventListener("click", async () => {
      if (!activeView || !data) return;
      try {
        setActiveView(await sendView("PATCH", `${viewsUrl()}/${activeView.uuid}`, snapshot()));
        statusEl.textContent = `Updated the view "${activeView.name}".`;
      } catch (e) {
        statusEl.textContent = `Couldn't update the view: ${e.message}`;
      }
    });
    viewButtons.remove.addEventListener("click", async () => {
      if (!activeView || !confirm(`Delete the saved view "${activeView.name}"? The graph stays as it is.`)) return;
      try {
        const name = activeView.name;
        await sendView("DELETE", `${viewsUrl()}/${activeView.uuid}`);
        setActiveView(null);
        await loadViews();
        statusEl.textContent = `Deleted the view "${name}".`;
      } catch (e) {
        statusEl.textContent = `Couldn't delete the view: ${e.message}`;
      }
    });
    viewDialog.addEventListener("click", (e) => {
      if (e.target.matches("[data-close-view]")) viewDialog.close();
    });
    viewForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = viewName.value.trim();
      if (!name) {
        viewError.textContent = "Give the view a name.";
        viewError.hidden = false;
        viewName.focus();
        return;
      }
      try {
        const view =
          dialogMode === "rename"
            ? await sendView("PATCH", `${viewsUrl()}/${activeView.uuid}`, { name })
            : await sendView("POST", viewsUrl(), { name, ...snapshot() });
        // Renaming keeps any unsaved changes unsaved.
        const dirty = dialogMode === "rename" && viewDirty;
        activeView = view;
        viewDirty = dirty;
        await loadViews(); // shows the state too
        viewDialog.close();
        statusEl.textContent = dialogMode === "rename" ? `Renamed the view to "${view.name}".` : `Saved the view "${view.name}".`;
      } catch (err) {
        viewError.textContent = err.message;
        viewError.hidden = false;
      }
    });
  }

  history.replaceState({ center, depth, project }, "", pageUrl());
  if (cfg.view) {
    applyView(cfg.view, false).then(loadViews);
  } else {
    load(center, false).then(loadViews);
  }
})();
