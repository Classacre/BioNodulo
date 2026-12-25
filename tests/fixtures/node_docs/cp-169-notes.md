# Cases of the assembly, alignment, Circos, chart, viral, BIOM, proteomics, QC, long-read, phylogeny, model-choice and population-genetics nodes

`mix-02`, `mix-06`, `mix-07`, `mix-11`, `mix-12`, `mix-21` and `mix-22` hold cases for the faults found when these nodes were compared with the documentation and source of their tools at the pinned version. Most cases failed before their node was repaired; a few only guard a value the tool accepts.

- `mix-11` is the portion that came in later, with CP-169b: the trees and the alignments they are built from (PhyML, RAxML-NG, rapidNJ, quicktree, ModelTest-NG, MUSCLE, AMAS), HybPiper and ANGSD. The majority-rule consensus of the Phylogenetic Tree Builder is not a command, so its cases live in `tests/test_phylogeny_nodes.py`.
- A case gives what a person fills in (`inputs`, small files in `make`) and what must follow: text the command holds (`has`) or does not hold (`lacks`), the names of the planned files (`files`), or the sentence of a refusal (`refuses`). `why` says what went wrong, `source` is the page that decides.
- To add one: read the source at the version the node pins, add the case to the file of its group, run `pytest tests/test_node_docs.py -k <file name>` and see it fail, then repair the node.
- What a command cannot show (a drawing, a parser of results, the output a file arrives on, the folder a step runs in) gets an ordinary test beside the tests of its family.
- The nodes that run inside the app (Cache Control, Notification, Sub-Workflow and the others of that family) make no command. Their cases are in `tests/nodes/workflow_enhancement/test_documented_behaviour.py`.
- When the same inputs give another result after a repair, raise `CACHE_VERSION`. Set it in one place: a value in the file of the node hides the one in the shared class.
