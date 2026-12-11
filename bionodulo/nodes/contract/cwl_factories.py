"""Execution factories of the three declarative CWL runtimes.

A NodeSpec names its runtime by one of these strings. They are part of every
contract digest, so their values never change.
"""

DECLARATIVE_CWL_FACTORY = "bionodulo.nodes.declarative_cwl:DeclarativeCwlNode"
CWL_REFERENCE_FACTORY = "bionodulo.nodes.cwl_reference_runtime:CwlReferenceNode"
CWL_OCI_FACTORY = "bionodulo.nodes.cwl_oci_runtime:CwlOciNode"

__all__ = ["CWL_OCI_FACTORY", "CWL_REFERENCE_FACTORY", "DECLARATIVE_CWL_FACTORY"]
