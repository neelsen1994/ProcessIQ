################################################
# This is a test script to verify that the graphviz library is working correctly.
# It creates a simple graph with two nodes and an edge between them, and then renders it as a PNG image.
################################################
from graphviz import Digraph

g = Digraph()
g.node("A")
g.node("B")
g.edge("A", "B")
g.render("test_graph", format="png")
