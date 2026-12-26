from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF

from .fund_flows import Share
from .graph_canvas import ROOT, GraphCanvas, NodeKey, arrange_peers


@dataclass
class GraphBranch:
    parent: NodeKey
    incoming: list[Share]
    outgoing: list[Share]
    flows: dict[NodeKey, dict[int, Share]] = field(default_factory=dict, init=False)

    def attach(self, graph: GraphCanvas) -> None:
        self.flows.clear()
        graph.hubs.add(self.parent)
        known = {key[0]: key for key in graph.targets}
        known[graph.address] = ROOT
        known[self.parent[0]] = self.parent
        existing = {
            (sender[0] or graph.address, recipient[0] or graph.address): (sender, recipient)
            for sender, recipient in graph.links
        }
        added = []
        for side, shares in enumerate((self.incoming, self.outgoing)):
            for share in shares:
                if share.address == self.parent[0]:
                    continue
                peer = known.get(share.address)
                if peer is None:
                    peer = (share.address, side)
                    known[share.address] = peer
                    graph.peers[peer] = share
                    added.append(peer)

                sender, recipient = (self.parent, peer) if side else (peer, self.parent)
                edge = (sender[0] or graph.address, recipient[0] or graph.address)
                if edge not in existing:
                    graph.links[sender, recipient] = share
                    existing[edge] = (sender, recipient)
                peer = existing[edge][side]
                self.flows.setdefault(peer, {})[side] = share

        if added:
            for key in added:
                graph.branch_flows[key] = self.flows[key]
                graph.branch_parents[key] = self.parent[0]
            self.place_nodes(graph, added)

    def place_nodes(self, graph: GraphCanvas, keys: list[NodeKey]) -> None:
        parent = graph.targets[self.parent].center()
        direction = -1 if parent.x() < graph.center.x() else 1
        anchor = parent + QPointF(direction * 340, 0)
        width = 240 if any(key[0] in graph.exchanges for key in keys) else 210
        positions = arrange_peers(keys, graph.peers, anchor, direction, width)
        bounds = QRectF()
        for rect in positions.values():
            bounds = bounds.united(rect)

        obstacles = sorted(
            (rect for rect in graph.node_rects().values()
             if rect.right() + 8 > bounds.left() and rect.left() - 8 < bounds.right()),
            key=QRectF.top,
        )
        above = below = 0.0
        for rect in obstacles:
            if rect.top() - 8 < bounds.bottom() + below and rect.bottom() + 8 > bounds.top() + below:
                below = rect.bottom() + 12 - bounds.top()
        for rect in reversed(obstacles):
            if rect.top() - 8 < bounds.bottom() + above and rect.bottom() + 8 > bounds.top() + above:
                above = rect.top() - 12 - bounds.bottom()

        offset = min(above, below, key=abs)
        for key, rect in positions.items():
            graph.targets[key] = rect.translated(0, offset)
