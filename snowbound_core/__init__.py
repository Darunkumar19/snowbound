"""Snowbound core: road graph, reachability, dispatch engines, simulator and benchmark.

Everything here is pure Python with no AWS imports, except ``snowbound_core.aws``,
which only the Lambdas import. pytest, the benchmark CLI and the Lambdas all run
this same code (it ships to AWS as the CoreLayer; see scripts/build_layer.py).
"""

__version__ = "0.1.0"
