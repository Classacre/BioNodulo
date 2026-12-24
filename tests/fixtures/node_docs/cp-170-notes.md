Notes on the CP-170 cases (late.json, later.json, mix-03.json, mix-04.json, mix-05.json, mix-13.json, mix-19.json)

The 127 cases hold one faulty command per repair that a command can show: arriba and ChiRA options,
the delimiters and single-value settings of the table nodes, BBTools and the trimmers, the assembly
and codon nodes, the tabix, cooler and BigWig nodes, abriTAMR sample IDs and the S3 key. A case names
the tool's own page or source line as its reason, so a later reader can check it without this package.

To add one: pick the file of the group, append an object with `finding`, `node`, the `inputs` a person
gives, and what the command must hold (`has`), must not hold (`lacks`), the files it plans (`files`) or
the sentence it is refused with (`refuses`), plus `why` in plain words and `source` as a link. `{tmp}`
is the folder of the test and `make` writes small files into it first. Write the case before the repair
and watch it fail; the format is in the docstring of tests/test_node_docs.py. Run only
`tests/test_node_docs.py` for them, never the whole suite.
