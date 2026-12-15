// Edge-label placement for the graph view (#62).
// Several relationships between the same two elements share one line, so
// their labels used to sit on top of each other at its midpoint. Instead,
// the labels of each node pair are stacked as a list centered on the line:
// stackEdgeLabels() gives each edge a vertical offset from the midpoint.
// Kept apart from graph.js (which needs a page) so tests can run it in Node.
(function (root) {
  "use strict";
  const LINE_HEIGHT = 12; // px between stacked labels (they are 10px text)

  // An edge end is a uuid before d3.forceLink resolves it, a node after.
  const endId = (end) => (end !== null && typeof end === "object" ? end.uuid : end);

  // Sets edge.labelOffset on every edge and returns the edges. Direction
  // doesn't matter: A->B and B->A are the same pair. A pair's labels are in
  // kind order (then uuid, so the order doesn't change between redraws).
  function stackEdgeLabels(edges) {
    const pairs = new Map();
    edges.forEach((e) => {
      const a = endId(e.source);
      const b = endId(e.target);
      const key = a < b ? `${a}|${b}` : `${b}|${a}`;
      if (!pairs.has(key)) pairs.set(key, []);
      pairs.get(key).push(e);
    });
    pairs.forEach((group) => {
      group.sort((x, y) => x.kind.localeCompare(y.kind) || String(x.uuid).localeCompare(String(y.uuid)));
      group.forEach((e, i) => {
        e.labelOffset = (i - (group.length - 1) / 2) * LINE_HEIGHT;
      });
    });
    return edges;
  }

  root.hominyGraphLabels = { stackEdgeLabels, LINE_HEIGHT };
  if (typeof module !== "undefined" && module.exports) module.exports = root.hominyGraphLabels;
})(typeof window !== "undefined" ? window : globalThis);
