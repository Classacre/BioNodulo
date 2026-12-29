# Cases of the csvtk, SeqKit, SeqFu, vcflib, TaxonKit, UniKmer, typing, spatial and utility nodes

`cp-160-generators` holds the cases for faults that many generated nodes shared. `csvtk-*`, `seqkit-*`, `seqfu`, `vcflib-*`, `mix-17` and `mix-20` hold the cases of single nodes. Most cases failed before their node was repaired; a few only guard a value the tool accepts.

- A case gives what a person fills in (`inputs`, small files in `make`) and what must follow: text the command holds (`has`) or does not hold (`lacks`), the names of the planned files (`files`), or the sentence of a refusal (`refuses`). `why` says what went wrong, `source` is the page that decides.
- To add one: read the source at the version the node pins, add the case to the file of its group, run `pytest tests/test_node_docs.py -k <file name>` and see it fail, then repair the node.
- Most of these nodes are generated ("Generated from the tool's own --help output" in the header). Never edit such a file: enter the correction in `scripts/node_corrections/`, whose `__init__.py` lists every entry, and generate the family again as `scripts/README.md` says.
- What a command cannot show (a table read after the run, the output a file arrives on) gets an ordinary test beside the tests of its family.
- When a node needs one of several inputs, or refuses its own defaults, add what it needs to `extra_inputs` in `tests/fixtures/node_library_rules.json`.
- When the same inputs give another result after a repair, raise the cache version: `"cache"` in the correction, `CACHE_VERSION` in a hand-written node.
