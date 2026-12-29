"""Shared Beacon2 query contracts for focused endpoint nodes."""
# ruff: noqa: F403,F405
from __future__ import annotations

from urllib.parse import quote_plus

from bionodulo.nodes.builtin._wrapped_tool_utils import *
from bionodulo.nodes.builtin.taxonomy_family.protein_contracts import ValidatedCommandContract
from bionodulo.nodes.builtin.wrapped_beacon_ucsc_family.adapter import asset_path


TOOLS_IUC_GIT_COMMIT = "8eb66da1f6f16fde92688ee6c500d2bcdc924a47"

_REFERENCE_NAME = (
    "Exact variation.location.sequence_id as stored in the collection; names such as 1 or chr1 are not "
    "translated, and data made by vcf2bff stores a different value for every variant"
)
_CNV_START = (
    "Only CNVs lying entirely between start and end are returned: lowest start, as stored "
    "(Beacon positions are 0-based, VCF position minus 1)"
)
_CNV_END = "Only CNVs lying entirely between start and end are returned: highest end, as stored"
_LOWEST_START = (
    "Lowest start position, not an exact position: variants at this 0-based position (VCF position minus 1) "
    "or anywhere after it match"
)
_NO_LENGTH_FILTER = (
    "Has no effect as a length filter: beacon2-search 2.2.4 compares it with the variant's position; leave empty"
)
_LENGTH_REFUSALS = {
    f"variant{limit}Length": (
        f"variant{limit}Length does not filter by length: beacon2-search 2.2.4 compares it with the "
        f"variant's {position} position; leave it empty"
    )
    for limit, position in (("Min", "start"), ("Max", "end"))
}


class BeaconContractNode(ValidatedCommandContract):
    """Beacon2 Galaxy query wrappers pinned to their exact Tools-IUC source."""

    GIT_URL = "https://github.com/galaxyproject/tools-iuc.git"
    GIT_COMMIT = TOOLS_IUC_GIT_COMMIT
    SOURCE_URL = (
        f"https://github.com/galaxyproject/tools-iuc/tree/{TOOLS_IUC_GIT_COMMIT}/tools/beacon2-import"
    )
    PACKAGE_CONSTRAINT = "beacon2-import==2.2.4"
    GALAXY_WRAPPER_VERSION_SOURCE = "Each endpoint retains its exact wrapper VERSION value."
    GALAXY_WRAPPER_GIT_COMMIT = TOOLS_IUC_GIT_COMMIT
    GALAXY_WRAPPER_SOURCE_URL = SOURCE_URL
    UPSTREAM_PACKAGE_GIT_COMMIT = ""
    UPSTREAM_PACKAGE_PIN_STATUS = (
        "The Galaxy wrapper and package version are pinned; no separate upstream package commit is recorded centrally."
    )
    EXIT_SEMANTICS = "Missing database credentials and invalid endpoint filters fail validation before submission."


class _Beacon2SearchBaseContract(BeaconContractNode):
    """Shared command rendering for Beacon2 import wrappers that query MongoDB collections."""

    REQUIRED_CONDA_PACKAGES = ["beacon2-import"]
    CATEGORY = "metadata"
    REQUIRED_EXECUTABLES = ["beacon2-search"]
    DOCUMENTATION_URL = "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    CITATION_DOIS = [BEACON2_IMPORT_DOI]
    CITATION_URLS = [f"{DOI_URL}{BEACON2_IMPORT_DOI}"]
    CITATION_TEXT = BEACON2_IMPORT_CITATION_TEXT
    VERSION = "2.2.4+galaxy0"
    CACHE_VERSION = "2.2.4-jsonresults"
    SHELL = True

    SEARCH_COLLECTION = ""
    OUTPUT_FILENAME = ""
    REQUIRED_QUERY_FLAGS: tuple[tuple[str, str, str, str], ...] = ()
    QUERY_FLAGS: tuple[tuple[str, str, str], ...] = ()
    TYPED_QUERY_FLAGS: tuple[tuple[str, str, str, str], ...] = ()
    QUERY_FLAG_OPTIONS: dict[str, list[str]] = {}
    # Inputs that cannot do what they say in this version, each with the reason it is refused.
    UNUSABLE_INPUTS: dict[str, str] = {}
    NEEDS_FILTER = False

    @classmethod
    def _db_host(cls, inputs: dict[str, Any]) -> str:
        return str(inputs.get("db_host", "127.0.0.1") or "127.0.0.1")

    @classmethod
    def _db_port(cls, inputs: dict[str, Any]) -> int:
        return int(inputs.get("db_port", 27017) or 27017)

    @classmethod
    def _credentials_path(cls, inputs: dict[str, Any]) -> str:
        return f"{_out(inputs)}/beacon2_db_auth.json"

    @classmethod
    def _credentials_json(cls, inputs: dict[str, Any]) -> str:
        credentials = {
            "db_auth_source": str(inputs.get("db_auth_source", "admin") or "admin"),
            "db_user": quote_plus(str(inputs.get("db_user", "root") or "root")),
            "db_password": quote_plus(str(inputs.get("db_password", "example") or "example")),
        }
        return json.dumps(credentials, indent=2)

    @classmethod
    def _is_set(cls, inputs: dict[str, Any], key: str) -> bool:
        value = inputs.get(key)
        return value is not None and str(value) != ""

    @classmethod
    def _subcommand(cls, inputs: dict[str, Any]) -> str:
        return cls.SEARCH_COLLECTION

    @classmethod
    def _required_args(cls, inputs: dict[str, Any]) -> list[str]:
        args: list[str] = []
        for key, flag, _type_name, _description in cls.REQUIRED_QUERY_FLAGS:
            args.extend([flag, str(inputs.get(key, ""))])
        return args

    @classmethod
    def _query_cmd(cls, inputs: dict[str, Any], credentials_path: str) -> list[str]:
        cmd = [
            "beacon2-search",
            cls._subcommand(inputs),
            "--db-host",
            cls._db_host(inputs),
            "--db-port",
            str(cls._db_port(inputs)),
            "--database",
            str(inputs.get("database", "")),
            "--collection",
            str(inputs.get("collection", "")),
            "--advance-connection",
            "--db-auth-config",
            credentials_path,
        ]
        cmd.extend(cls._required_args(inputs))
        for key, flag, _description in cls.QUERY_FLAGS:
            if cls._is_set(inputs, key) and key not in cls.UNUSABLE_INPUTS:
                cmd.extend([flag, str(inputs[key])])
        cmd.extend([">", f"{_out(inputs)}/{cls.OUTPUT_FILENAME}"])
        return cmd

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        out = _out(inputs)
        credentials_path = cls._credentials_path(inputs)
        config = f"cat > {shlex.quote(credentials_path)} <<'JSON'\n{cls._credentials_json(inputs)}\nJSON\n"
        as_json = ["python", asset_path("beacon2_findings_to_json.py"), f"{out}/{cls.OUTPUT_FILENAME}"]
        return " && ".join(
            [
                f"mkdir -p {shlex.quote(out)}",
                f"{config}{_shell_join(cls._query_cmd(inputs, credentials_path))}",
                _shell_join(as_json),
            ]
        )

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / cls.OUTPUT_FILENAME]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        if not str(inputs.get("database", "")).strip():
            return "database is required"
        if not str(inputs.get("collection", "")).strip():
            return "collection is required"
        try:
            cls._db_port(inputs)
        except (TypeError, ValueError):
            return "db_port must be an integer"
        for key, _flag, type_name, _description in cls.REQUIRED_QUERY_FLAGS:
            value = inputs.get(key)
            if value is None or str(value) == "":
                return f"{key} is required"
            if type_name == "INT":
                try:
                    int(value)
                except (TypeError, ValueError):
                    return f"{key} must be an integer"
        for key, _flag, type_name, _description in cls.TYPED_QUERY_FLAGS:
            value = inputs.get(key)
            if value is not None and str(value) != "":
                if type_name == "INT":
                    try:
                        int(value)
                    except (TypeError, ValueError):
                        return f"{key} must be an integer"
                options = cls.QUERY_FLAG_OPTIONS.get(key)
                if options is not None and str(value) not in options:
                    return f"{key} must be one of: {', '.join(options)}"
        for key, _flag, _description in cls.QUERY_FLAGS:
            value = inputs.get(key)
            options = cls.QUERY_FLAG_OPTIONS.get(key)
            if options is not None and value is not None and str(value) != "" and str(value) not in options:
                return f"{key} must be one of: {', '.join(options)}"
        for key, reason in cls.UNUSABLE_INPUTS.items():
            if cls._is_set(inputs, key):
                return reason
        if cls.NEEDS_FILTER and not cls._has_filter(inputs):
            return (
                f"set at least one filter: beacon2-search {cls.SEARCH_COLLECTION} stops without one, "
                "and a 0 does not count as a filter"
            )
        return True

    @classmethod
    def _has_filter(cls, inputs: dict[str, Any]) -> bool:
        numbers = {key for key, _flag, type_name, _description in cls.TYPED_QUERY_FLAGS if type_name == "INT"}
        return any(
            cls._is_set(inputs, key) and not (key in numbers and int(inputs[key]) == 0)
            for key, _flag, _description in cls.QUERY_FLAGS
        )

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        optional: dict[str, Any] = {
            "db_host": ("STRING", {"default": "127.0.0.1", "description": "Hostname or IP address of the Beacon MongoDB database"}),
            "db_port": ("INT", {"default": 27017, "description": "Port of the Beacon MongoDB database"}),
            "db_auth_source": (
                "STRING",
                {"default": "admin", "advanced": True, "description": "MongoDB authentication source for Beacon2 queries"},
            ),
            "db_user": (
                "STRING",
                {"default": "root", "advanced": True, "description": "MongoDB username for Beacon2 queries"},
            ),
            "db_password": (
                "STRING",
                {"default": "example", "advanced": True, "description": "MongoDB password for Beacon2 queries"},
            ),
        }
        for key, _flag, description in cls.QUERY_FLAGS:
            metadata: dict[str, Any] = {"default": "", "description": description}
            options = cls.QUERY_FLAG_OPTIONS.get(key)
            if options is not None:
                metadata["options"] = options
            optional[key] = ("STRING", metadata)
        for key, _flag, type_name, description in cls.TYPED_QUERY_FLAGS:
            metadata = {"default": "", "description": description}
            options = cls.QUERY_FLAG_OPTIONS.get(key)
            if options is not None:
                metadata["options"] = options
            optional[key] = (type_name, metadata)
        required: dict[str, Any] = {
            "database": ("STRING", {"description": "Targeted Beacon database"}),
            "collection": ("STRING", {"description": "Targeted Beacon collection in the selected database"}),
        }
        for key, _flag, type_name, description in cls.REQUIRED_QUERY_FLAGS:
            required[key] = (type_name, {"description": description})
        return {
            "required": required,
            "optional": optional,
            "hidden": {"output": ("STRING", {})},
        }

class _Beacon2AnalysesContract(_Beacon2SearchBaseContract):
    """Query the analyses collection in a Beacon database."""

    LEGACY_NODE_ID = "beacon2_analyses"
    DISPLAY_NAME = "Beacon2 Analyses"
    DESCRIPTION = "Query the analyses collection in a Beacon database for bioinformatic procedures that identify variants."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_analyses",
        "Beacon2 Analyses",
        "beacon2-search analyses",
        "analyses collection",
        "bioinformatic procedures",
        "variant caller",
        "pipelineName",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_analyses_query",)
    SEARCH_COLLECTION = "analyses"
    NEEDS_FILTER = True
    OUTPUT_FILENAME = "analyses_query_findings.json"
    QUERY_FLAGS = (
        ("aligner", "--aligner", "Reference to mapping or alignment software, such as bwa-0.7.8"),
        ("analysisDate", "--analysisDate", "Date at which analysis was performed"),
        ("biosampleId", "--biosampleId", "ID of the biosample this analysis reports on"),
        ("identification", "--identification", "Analysis reference ID, external accession, or internal ID"),
        ("individualId", "--individualId", "ID of the individual this analysis reports on"),
        ("pipelineName", "--pipelineName", "Analysis pipeline and version"),
        ("pipelineRef", "--pipelineRef", "Link to the analysis pipeline resource"),
        ("runId", "--runId", "Run identifier, external accession, or internal ID"),
        ("variantCaller", "--variantCaller", "Variant calling software or pipeline"),
    )

class _Beacon2BiosamplesContract(_Beacon2SearchBaseContract):
    """Query the biosamples collection in a Beacon database."""

    LEGACY_NODE_ID = "beacon2_biosamples"
    DISPLAY_NAME = "Beacon2 Biosamples"
    DESCRIPTION = "Query the biosamples collection in a Beacon database for samples taken from individuals."
    VERSION = "1.0.0"
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_biosamples",
        "Beacon2 Biosamples",
        "beacon2-search biosamples",
        "biosamples collection",
        "samples taken from individuals",
        "biosampleStatus",
        "sampleOriginDetail",
        "tumorProgression",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_biosamples_query",)
    SEARCH_COLLECTION = "biosamples"
    NEEDS_FILTER = True
    OUTPUT_FILENAME = "biosamples_query_findings.json"
    UNUSABLE_INPUTS = {
        "diagnosticMarkers": (
            "diagnosticMarkers has no effect: beacon2-search 2.2.4 never uses it, "
            "so unfiltered biosamples would come back as matches; leave it empty"
        ),
    }
    QUERY_FLAGS = (
        ("biosampleStatus", "--biosampleStatus", "Exact ontology label, not the ontology ID, of the sample status, such as abnormal sample"),
        ("collectionDate", "--collectionDate", "Date of biosample collection in ISO8601 format"),
        ("collectionMoment", "--collectionMoment", "Age or duration at sample collection in ISO8601 duration format"),
        ("identification", "--identification", "Biosample identifier, external accession, or internal ID"),
        ("diagnosticMarkers", "--diagnosticMarkers", "Has no effect: beacon2-search 2.2.4 never uses it in the query; leave empty"),
        ("histologicalDiagnosis", "--histologicalDiagnosis", "Exact ontology label, not the ontology ID, of the histological diagnosis"),
        ("obtentionProcedure", "--obtentionProcedure", "Exact ontology label, not the ontology ID, of the sample obtention procedure"),
        ("pathologicalStage", "--pathologicalStage", "Exact ontology label, not the ontology ID, of the pathological stage"),
        ("pathologicalTnmFinding", "--pathologicalTnmFinding", "Exact ontology label, not the ontology ID, of the pathological TNM finding"),
        ("featureType", "--featureType", "Exact ontology label, not the ontology ID, of a phenotype feature"),
        ("severity", "--severity", "Exact ontology label, not the ontology ID, of the condition severity"),
        ("sampleOriginDetail", "--sampleOriginDetail", "Exact ontology label, not the ontology ID, of the tissue or sample origin"),
        ("sampleOriginType", "--sampleOriginType", "Exact ontology label, not the ontology ID, of the category of sample origin"),
        ("sampleProcessing", "--sampleProcessing", "Exact ontology label, not the ontology ID, of the specimen processing"),
        ("sampleStorage", "--sampleStorage", "Exact ontology label, not the ontology ID, of the specimen storage"),
        ("tumorGrade", "--tumorGrade", "Exact ontology label, not the ontology ID, of the tumor grade"),
        ("tumorProgression", "--tumorProgression", "Exact ontology label, not the ontology ID, of the tumor progression"),
    )

class _Beacon2BracketContract(_Beacon2SearchBaseContract):
    """Query Beacon genomic variations by bracketed start and end ranges."""

    LEGACY_NODE_ID = "beacon2_bracket"
    DISPLAY_NAME = "Beacon2 Bracket"
    DESCRIPTION = "Query Beacon genomic variations by sequence ranges for both start and end positions."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_bracket",
        "Beacon2 Bracket",
        "beacon2-search bracket",
        "bracket query",
        "genomic variation range",
        "copy number variation",
        "structural variant range",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_bracket_query",)
    SEARCH_COLLECTION = "bracket"
    OUTPUT_FILENAME = "bracket_query_findings.json"
    REQUIRED_QUERY_FLAGS = (
        ("start_minimum", "--start-minimum", "INT", "Lowest start position, 0-based (VCF position minus 1)"),
        ("start_maximum", "--start-maximum", "INT", "Highest start position, 0-based (VCF position minus 1)"),
        ("end_minimum", "--end-minimum", "INT", "Lowest end position, 0-based, end not included"),
        ("end_maximum", "--end-maximum", "INT", "Highest end position, 0-based, end not included"),
    )
    QUERY_FLAGS = (
        ("variantType", "--variantType", "Targeted variant type to search for"),
        ("referenceName", "--referenceName", _REFERENCE_NAME),
    )

    @classmethod
    def _required_args(cls, inputs: dict[str, Any]) -> list[str]:
        args: list[str] = []
        for key, flag, _type_name, _description in cls.REQUIRED_QUERY_FLAGS:
            value = str(inputs.get(key, ""))
            # The tool reads 0 as a missing value; as a lower limit, -1 allows the same positions.
            if key.endswith("_minimum") and value == "0":
                value = "-1"
            args.extend([flag, value])
        return args

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        answer = super().VALIDATE_INPUTS(inputs)
        if answer is not True:
            return answer
        for key in ("start_maximum", "end_maximum"):
            if int(inputs[key]) == 0:
                return f"{key} cannot be 0: beacon2-search reads 0 as a missing value; use 1 or more"
        return True

class _Beacon2CNVContract(_Beacon2SearchBaseContract):
    """Query Beacon copy number variants from genomicVariations."""

    LEGACY_NODE_ID = "beacon2_cnv"
    DISPLAY_NAME = "Beacon2 CNV"
    DESCRIPTION = (
        "Query copy number variants: only those lying entirely between start and end are returned, not ones "
        "that merely overlap. Expects flat CNV records (variantInternalId, definitions.Location, variantState), "
        "not standard Beacon v2 genomicVariations records."
    )
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_cnv",
        "Beacon2 CNV",
        "beacon2-search cnv",
        "copy number variants",
        "genomicVariations",
        "variantStateId",
        "copy number loss",
        "copy number gain",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_cnv_query",)
    SEARCH_COLLECTION = "cnv"
    NEEDS_FILTER = True
    OUTPUT_FILENAME = "cnv_query_findings.json"
    VARIANT_STATE_OPTIONS = [
        "",
        "EFO:0030070",
        "EFO:0030071",
        "EFO:0030072",
        "EFO:0030073",
        "EFO:0030067",
        "EFO:0030068",
        "EFO:0020073",
        "EFO:0030069",
    ]
    QUERY_FLAGS = (
        ("variantInternalId", "--variantInternalId", "Variant internal ID, such as 11:52900000-134452384:DEL"),
        ("analysisId", "--analysisId", "Analysis identifier"),
        ("individualId", "--individualId", "Individual identifier"),
        ("start", "--start", _CNV_START),
        ("end", "--end", _CNV_END),
        ("chromosome", "--chromosome", "Chromosome number without chr prefix"),
        ("variantStateId", "--variantStateId", "Copy-number state ontology term"),
        ("sequenceId", "--sequenceId", "Reference sequence ID, such as refseq:NC_000011.10"),
        ("variantType", "--variantType", "Variant type such as DEL or DUP"),
        ("primarySite", "--primarySite", "Primary site, such as breast or brain"),
        ("diseaseType", "--diseaseType", "Disease type"),
        ("gene", "--gene", "Gene name, such as BRCA1"),
    )
    TYPED_QUERY_FLAGS = (
        ("start", "--start", "INT", _CNV_START),
        ("end", "--end", "INT", _CNV_END),
    )
    QUERY_FLAG_OPTIONS = {"variantStateId": VARIANT_STATE_OPTIONS}

class _Beacon2CohortsContract(_Beacon2SearchBaseContract):
    """Query the cohorts collection in a Beacon database."""

    LEGACY_NODE_ID = "beacon2_cohorts"
    DISPLAY_NAME = "Beacon2 Cohorts"
    DESCRIPTION = "Query the cohorts collection in a Beacon database for populations or groups sharing common attributes."
    VERSION = "1.0.0"
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_cohorts",
        "Beacon2 Cohorts",
        "beacon2-search cohorts",
        "cohorts collection",
        "cohortDataTypes",
        "cohortType",
        "genders",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_cohorts_query",)
    SEARCH_COLLECTION = "cohorts"
    NEEDS_FILTER = True
    OUTPUT_FILENAME = "cohorts_query_findings.json"
    QUERY_FLAGS = (
        ("cohortDataTypes", "--cohortDataTypes", "Type of cohort data, such as clinical history"),
        ("cohortDesign", "--cohortDesign", "Study-design plan or protocol, such as longitudinal study design"),
        ("cohortSize", "--cohortSize", "Count of unique individuals in the cohort"),
        ("identification", "--identification", "Cohort identifier, such as cohort0001"),
        ("cohortType", "--cohortType", "Cohort type by definition, such as study-defined"),
        ("genders", "--genders", "Gender filter for the cohort"),
        ("name", "--name", "Name of the cohort"),
    )
    TYPED_QUERY_FLAGS = (
        ("cohortSize", "--cohortSize", "INT", "Count of unique individuals in the cohort"),
    )
    QUERY_FLAG_OPTIONS = {"genders": ["", "male", "female"]}

class _Beacon2DatasetsContract(_Beacon2SearchBaseContract):
    """Query the datasets collection in a Beacon database."""

    LEGACY_NODE_ID = "beacon2_datasets"
    DISPLAY_NAME = "Beacon2 Datasets"
    DESCRIPTION = "Query the datasets collection in a Beacon database for repositories containing variants or individuals."
    VERSION = "1.0.0"
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_datasets",
        "Beacon2 Datasets",
        "beacon2-search datasets",
        "datasets collection",
        "dataUseConditions",
        "ontologyModifiers",
        "repository",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_datasets_query",)
    SEARCH_COLLECTION = "datasets"
    NEEDS_FILTER = True
    OUTPUT_FILENAME = "datasets_query_findings.json"
    QUERY_FLAGS = (
        ("dataUseConditions", "--dataUseConditions", "Data-use conditions applying to this dataset"),
        ("ontologyModifiers", "--ontologyModifiers", "Ontology modifiers that further specify the dataset"),
        ("identification", "--identification", "Unique identifier of the dataset"),
        ("name", "--name", "Name of the dataset"),
    )

class _Beacon2GeneContract(_Beacon2SearchBaseContract):
    """Query Beacon genomic variants by gene symbol."""

    LEGACY_NODE_ID = "beacon2_gene"
    DISPLAY_NAME = "Beacon2 Gene"
    DESCRIPTION = "Query Beacon genomic variants by HGNC gene symbol."
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_gene",
        "Beacon2 Gene",
        "beacon2-search gene",
        "geneId",
        "HGNC gene symbol",
        "genomic variants",
        "aminoacidChange",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_gene_query",)
    SEARCH_COLLECTION = "gene"
    OUTPUT_FILENAME = "gene_query_findings.json"
    UNUSABLE_INPUTS = _LENGTH_REFUSALS
    REQUIRED_QUERY_FLAGS = (
        ("geneId", "--geneId", "STRING", "HGNC gene symbol used to query Beacon variants"),
    )
    QUERY_FLAGS = (
        ("alternateBases", "--alternateBases", "Targeted alternate bases to search for"),
        ("variantType", "--variantType", "Targeted variant type to search for"),
        ("aminoacidChange", "--aminoacidChange", "Targeted amino-acid change to search for"),
        ("variantMinLength", "--variantMinLength", _NO_LENGTH_FILTER),
        ("variantMaxLength", "--variantMaxLength", _NO_LENGTH_FILTER),
    )
    TYPED_QUERY_FLAGS = (
        ("variantMinLength", "--variantMinLength", "INT", _NO_LENGTH_FILTER),
        ("variantMaxLength", "--variantMaxLength", "INT", _NO_LENGTH_FILTER),
    )

class _Beacon2IndividualsContract(_Beacon2SearchBaseContract):
    """Query the individuals collection in a Beacon database."""

    LEGACY_NODE_ID = "beacon2_individuals"
    DISPLAY_NAME = "Beacon2 Individuals"
    DESCRIPTION = "Query the individuals collection in a Beacon database for patients or healthy controls."
    VERSION = "1.0.0"
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_individuals",
        "Beacon2 Individuals",
        "beacon2-search individuals",
        "individuals collection",
        "patients",
        "healthy controls",
        "geographicOrigin",
        "familyHistory",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_individuals_query",)
    SEARCH_COLLECTION = "individuals"
    NEEDS_FILTER = True
    OUTPUT_FILENAME = "individuals_query_findings.json"
    QUERY_FLAGS = (
        ("ageGroup", "--ageGroup", "Exact label under diseases.ageOfOnset.ageGroup, such as Adult 18-65 Years Old; ages at onset are not searched"),
        ("diseaseCode", "--diseaseCode", "Exact ontology label, not the code, of the disease, such as Spinocerebellar ataxia 1"),
        ("familyHistory", "--familyHistory", "Matches only data that stores this as plain text; Beacon v2 model data (true/false) never matches"),
        ("severity", "--severity", "Matches only data that stores this as plain text; Beacon v2 model data (an ontology term) never matches"),
        ("stage", "--stage", "Matches only data that stores this as plain text; Beacon v2 model data (an ontology term) never matches"),
        ("ethnicity", "--ethnicity", "Exact ontology label, not the ontology ID, of the ethnicity"),
        ("geographicOrigin", "--geographicOrigin", "Exact ontology label, not the ontology ID, of the geographic origin"),
        ("identification", "--identification", "Individual identifier or internal ID"),
        ("assayCode", "--assayCode", "Exact assay label, not the code, searched under measures (Beacon v2.0/2.1), not measurements"),
        ("sex", "--sex", "Sex filter"),
    )
    QUERY_FLAG_OPTIONS = {
        "familyHistory": ["", "true", "false"],
        "sex": ["", "male", "female"],
    }

class _Beacon2RangeContract(_Beacon2SearchBaseContract):
    """Query Beacon genomic variants by sequence range."""

    LEGACY_NODE_ID = "beacon2_range"
    DISPLAY_NAME = "Beacon2 Range"
    DESCRIPTION = (
        "Query Beacon genomic variants overlapping a start and end position range (0-based, end not included). "
        "With alternateBases or aminoacidChange, only variants lying entirely inside the range are returned."
    )
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_range",
        "Beacon2 Range",
        "beacon2-search range",
        "range query",
        "genomic variants",
        "start",
        "end",
        "referenceName",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_ranged_query",)
    SEARCH_COLLECTION = "range"
    OUTPUT_FILENAME = "ranged_query_findings.json"
    REQUIRED_QUERY_FLAGS = (
        ("start", "--start", "INT", "Start of the range, 0-based (VCF position minus 1)"),
        ("end", "--end", "INT", "End of the range, 0-based and not included"),
    )
    QUERY_FLAGS = (
        ("referenceName", "--referenceName", _REFERENCE_NAME),
        ("alternateBases", "--alternateBases", "Targeted alternate bases to search for"),
        ("variantType", "--variantType", "Targeted variant type to search for"),
        ("aminoacidChange", "--aminoacidChange", "Targeted amino-acid change to search for"),
        ("variantMinLength", "--variantMinLength", _NO_LENGTH_FILTER),
        ("variantMaxLength", "--variantMaxLength", _NO_LENGTH_FILTER),
    )
    TYPED_QUERY_FLAGS = (
        ("variantMinLength", "--variantMinLength", "INT", _NO_LENGTH_FILTER),
        ("variantMaxLength", "--variantMaxLength", "INT", _NO_LENGTH_FILTER),
    )
    UNUSABLE_INPUTS = _LENGTH_REFUSALS

    # beacon2-search range names the start and end fields twice in its query, so --start and --end never
    # reach the database. The overlap query is therefore asked through bracket, which has no allele filters;
    # with those, range is used and the positions go in the two options it does compare them with.
    @classmethod
    def _has_allele_filter(cls, inputs: dict[str, Any]) -> bool:
        return cls._is_set(inputs, "alternateBases") or cls._is_set(inputs, "aminoacidChange")

    @classmethod
    def _subcommand(cls, inputs: dict[str, Any]) -> str:
        return "range" if cls._has_allele_filter(inputs) else "bracket"

    @classmethod
    def _required_args(cls, inputs: dict[str, Any]) -> list[str]:
        start, end = int(inputs.get("start", 0)), int(inputs.get("end", 0))
        if cls._has_allele_filter(inputs):
            # --start and --end are only checked for being there, and 0 counts as not there.
            return [
                "--start", str(start or -1), "--end", str(end),
                "--variantMinLength", str(start), "--variantMaxLength", str(end),
            ]
        return [
            "--start-minimum", "-1", "--start-maximum", str(end - 1),
            "--end-minimum", str(start + 1), "--end-maximum", str(2**31 - 1),
        ]

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        answer = super().VALIDATE_INPUTS(inputs)
        if answer is not True:
            return answer
        start, end = int(inputs["start"]), int(inputs["end"])
        if start < 0:
            return "start must be 0 or more: positions are 0-based"
        if end <= start:
            return (
                "end must be larger than start: positions are 0-based and end is not included, "
                "so the single base at start N needs end N+1"
            )
        if end == 1 and not cls._has_allele_filter(inputs):
            return "end must be at least 2: beacon2-search reads a limit of 0 as missing"
        return True

class _Beacon2RunsContract(_Beacon2SearchBaseContract):
    """Query the runs collection in a Beacon database."""

    LEGACY_NODE_ID = "beacon2_runs"
    DISPLAY_NAME = "Beacon2 Runs"
    DESCRIPTION = "Query the runs collection in a Beacon database for sequencing and library preparation metadata."
    VERSION = "1.0.0"
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_runs",
        "Beacon2 Runs",
        "beacon2-search runs",
        "runs collection",
        "sequencing runs",
        "libraryLayout",
        "librarySource",
        "platformModel",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_runs_query",)
    SEARCH_COLLECTION = "runs"
    NEEDS_FILTER = True
    OUTPUT_FILENAME = "runs_query_findings.json"
    QUERY_FLAGS = (
        ("identification", "--identification", "Run identifier"),
        ("individualId", "--individualId", "Reference to the individual ID, such as TCGA-AO-A0JJ"),
        ("libraryLayout", "--libraryLayout", "Library layout, such as PAIRED or SINGLE"),
        ("librarySelection", "--librarySelection", "Selection method for library preparation, such as RANDOM or RT-PCR"),
        ("librarySource", "--librarySource", "Source of the sequencing or hybridization library"),
        ("libraryStrategy", "--libraryStrategy", "Library strategy, such as WGS"),
        ("platform", "--platform", "General platform technology label, such as Illumina"),
        ("platformModel", "--platformModel", "Experimental platform model or methodology, such as Illumina HiSeq 3000"),
        ("runDate", "--runDate", "Date at which the experiment was performed"),
    )

class _Beacon2SequenceContract(_Beacon2SearchBaseContract):
    """Query Beacon for a precise alternate/reference sequence."""

    LEGACY_NODE_ID = "beacon2_sequence"
    DISPLAY_NAME = "Beacon2 Sequence"
    DESCRIPTION = (
        "Query Beacon for variants with a given reference and alternate allele. A start position is the lowest "
        "one searched, not an exact position: check the positions of the returned records."
    )
    SEARCH_ALIASES = [
        BIONODULO_BUILTIN_ALIAS,
        "Beacon2",
        "Beacon v2",
        "beacon2_sequence",
        "Beacon2 Sequence",
        "beacon2-search sequence",
        "sequence query",
        "alternateBases",
        "referenceBases",
        "SNV",
        "INDEL",
    ]
    RETURN_TYPES = ("JSON",)
    RETURN_NAMES = ("out_sequence_query",)
    SEARCH_COLLECTION = "sequence"
    OUTPUT_FILENAME = "sequenced_query_findings.json"
    REQUIRED_QUERY_FLAGS = (
        ("alternateBases", "--alternateBases", "STRING", "Alternate bases to query for"),
        ("referenceBases", "--referenceBases", "STRING", "Reference bases to query against"),
    )
    QUERY_FLAGS = (
        ("referenceName", "--referenceName", _REFERENCE_NAME),
        ("start", "--start", _LOWEST_START),
        (
            "collectionIds",
            "--collectionIds",
            "Cannot be used: beacon2-search 2.2.4 sends it in a form the database refuses; leave empty",
        ),
    )
    TYPED_QUERY_FLAGS = (
        ("start", "--start", "INT", _LOWEST_START),
    )
    UNUSABLE_INPUTS = {
        "collectionIds": (
            "collectionIds cannot be used: beacon2-search 2.2.4 sends it in a form the database refuses; "
            "leave it empty"
        ),
    }
