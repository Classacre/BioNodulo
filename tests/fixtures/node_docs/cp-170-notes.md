Notes on the CP-170 cases (late, later, mix-03, mix-04, mix-05, mix-13, mix-19)

The 132 cases hold one faulty command per repair that a command can show: arriba and ChiRA options, the
delimiters and single-value settings of the table nodes, BBTools and the trimmers, the assembly and codon
nodes, tabix, cooler and BigWig, abriTAMR sample IDs and the S3 key. Each names the tool's own page or
source line, so a later reader can check it without this package. The last five came with the review
fixes: the graph shovill plans for each of its assemblers, and CheRRI's context in bases.

A case runs on Windows and on Linux (the package gate runs the suite on GitHub's machines). Do not expect
the quotes shlex puts around a path: a Windows path holds backslashes and is quoted, the same path on
Linux is not. Name the file and the arguments after it as separate entries of `has` instead. Plan outputs
under the step's own folder, never an absolute path such as /work: PLAN_OUTPUTS makes the folder.

To add one: append an object to the file of its group with `finding`, `node`, the `inputs` a person gives,
and what the command must hold (`has`), must not hold (`lacks`), the files it plans (`files`) or the
sentence it is refused with (`refuses`), plus `why` in plain words and `source` as a link. `{tmp}` is the
folder of the test and `make` writes small files into it first. Write the case before the repair and watch
it fail. The format is in the docstring of tests/test_node_docs.py; run that file alone for them.
