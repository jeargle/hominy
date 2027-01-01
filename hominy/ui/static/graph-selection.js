// Selecting groups of nodes in the graph view (#94).
// Kept apart from graph.js (which needs a page) so tests can run it in Node.
(function (root) {
  "use strict";

  // A copy of the set with the value added, or removed if it was there.
  function toggled(set, value) {
    const next = new Set(set);
    if (!next.delete(value)) next.add(value);
    return next;
  }

  // The rectangle between two corners, dragged in any direction.
  function rectBetween(a, b) {
    return {
      x: Math.min(a.x, b.x),
      y: Math.min(a.y, b.y),
      width: Math.abs(a.x - b.x),
      height: Math.abs(a.y - b.y),
    };
  }

  // The nodes whose centers are in the rectangle (edges included).
  function nodesInRect(nodes, rect) {
    return nodes.filter(
      (n) => n.x >= rect.x && n.x <= rect.x + rect.width && n.y >= rect.y && n.y <= rect.y + rect.height
    );
  }

  root.hominyGraphSelection = { toggled, rectBetween, nodesInRect };
  if (typeof module !== "undefined" && module.exports) module.exports = root.hominyGraphSelection;
})(typeof window !== "undefined" ? window : globalThis);
