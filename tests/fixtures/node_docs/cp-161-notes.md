# Documented cases of the tool nodes

- Each JSON file here belongs to one group of nodes. A case gives a node its inputs and says what the command must hold (`has`), must not hold (`lacks`), which files are planned (`files`), or which word the refusal holds (`refuses`).
- Every case stands for a fault that a node once had against the documentation or source of its tool. `why` says what went wrong, `source` is the address that decides, at the pinned version of the tool.
- `tests/test_node_docs.py` runs all cases; its docstring explains the format. No tool is started: a case proves the command, not the result of the tool.
- To add one: read the source at the pinned version, append a case to the file of the group (or add a new `<group>.json`), run `pytest tests/test_node_docs.py -k <group>` and see it fail, then repair the node.
- Inputs get the declared defaults first, as in a run. `{tmp}` is a folder of the test, and `make` lists small files to put there.
- If the same inputs now give another result, raise `CACHE_VERSION` of the node, so that a result made with the fault is not replayed.
- A fault in reading results or in a drawing does not show in a command: give it an ordinary test in the test file of its family.
