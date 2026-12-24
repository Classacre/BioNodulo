# Cases of the metagenomics, annotation, HyPhy, Beacon2 and related tool nodes

`ampvis2`, `annotation-1`, `annotation-2`, `beacon2`, `hyphy` and `mix-08` to `mix-18` hold cases for the faults found when these nodes were compared with the documentation and source of their tools at the pinned version. A case failed before its node was repaired; a few only guard a value the tool accepts.

- A case gives what a person fills in (`inputs`, small files in `make`) and what must follow: text the command holds (`has`) or does not hold (`lacks`), the names of the planned files (`files`), or the sentence of a refusal (`refuses`). `why` says what went wrong, `source` is the page that decides.
- To add one: read the source at the version the node pins, add the case to the file of its group, run `pytest tests/test_node_docs.py -k <file name>` and see it fail, then repair the node.
- What a command cannot show (a script written before the run, a parser of results, the port a file arrives on, the folder a step runs in) gets an ordinary test beside the tests of its family. The ampvis2 scripts are tested in `tests/galaxy_parity/test_ampvis2.py` for that reason, and `RUN_IN_NODE_OUTPUT_DIR` of abriTAMR (N0058) in `tests/galaxy_parity/test_annotation.py`.
