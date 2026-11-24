"""The contract between the editor, the backend and the website.

Every payload that crosses one of those boundaries is declared here once, as a
pydantic model or a constant. ``python -m bionodulo.contract export --out
contract`` turns the declarations into the files the other side reads: a JSON
Schema bundle, TypeScript declarations and one example document per model
(see ``contract/README.md``).

Nothing in this package imports the rest of ``bionodulo``, so the cloud worker,
the desktop bundle and small tools can import it on its own.
"""
