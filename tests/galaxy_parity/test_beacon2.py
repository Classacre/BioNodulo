from __future__ import annotations

from pathlib import Path

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_beacon2_analyses_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_analyses"]

    assert node_info["display_name"] == "Beacon2 Analyses"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == (
        "Query the analyses collection in a Beacon database for bioinformatic procedures that identify variants."
    )
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_analyses_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search analyses" in node_info["search_aliases"]
    assert node_info["version"] == "2.2.4+galaxy0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["optional"]["db_host"][1]["default"] == "127.0.0.1"
    assert node_info["input"]["optional"]["db_port"][1]["default"] == 27017
    assert node_info["input"]["optional"]["pipelineName"][1]["default"] == ""
    assert node_info["input"]["optional"]["variantCaller"][1]["default"] == ""


def test_beacon2_analyses_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_analyses")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "individualId": "NA24694",
            "biosampleId": "S0002",
            "aligner": "bwa-0.7.8",
            "pipelineName": "GATK Pipeline 4.2.3.0",
            "identification": "refvar-66bf2f3c0db372483f7bd37b",
            "output": "/work/beacon2_analyses",
        }
    ) == (
        "mkdir -p /work/beacon2_analyses && "
        "cat > /work/beacon2_analyses/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search analyses --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_analyses/beacon2_db_auth.json --aligner bwa-0.7.8 --biosampleId S0002 "
        "--identification refvar-66bf2f3c0db372483f7bd37b --individualId NA24694 "
        "--pipelineName 'GATK Pipeline 4.2.3.0' > /work/beacon2_analyses/analyses_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_analyses" / "analyses_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "db_port": "bad"}) == (
        "db_port must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) is True


def test_beacon2_biosamples_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_biosamples"]

    assert node_info["display_name"] == "Beacon2 Biosamples"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == "Query the biosamples collection in a Beacon database for samples taken from individuals."
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_biosamples_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search biosamples" in node_info["search_aliases"]
    assert node_info["version"] == "1.0.0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["optional"]["db_host"][1]["default"] == "127.0.0.1"
    assert node_info["input"]["optional"]["db_port"][1]["default"] == 27017
    assert node_info["input"]["optional"]["biosampleStatus"][1]["default"] == ""
    assert node_info["input"]["optional"]["sampleOriginDetail"][1]["default"] == ""
    assert node_info["input"]["optional"]["tumorProgression"][1]["default"] == ""


def test_beacon2_biosamples_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_biosamples")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "biosampleStatus": "abnormal sample",
            "collectionDate": "2021-04-23",
            "sampleOriginDetail": "wall of urinary bladde",
            "tumorGrade": "Grade 2 Lesion",
            "tumorProgression": "Primary Malignant Neoplasm",
            "output": "/work/beacon2_biosamples",
        }
    ) == (
        "mkdir -p /work/beacon2_biosamples && "
        "cat > /work/beacon2_biosamples/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search biosamples --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_biosamples/beacon2_db_auth.json --biosampleStatus 'abnormal sample' "
        "--collectionDate 2021-04-23 --sampleOriginDetail 'wall of urinary bladde' "
        "--tumorGrade 'Grade 2 Lesion' --tumorProgression 'Primary Malignant Neoplasm' "
        "> /work/beacon2_biosamples/biosamples_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_biosamples" / "biosamples_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "db_port": "bad"}) == (
        "db_port must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) is True


def test_beacon2_bracket_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_bracket"]

    assert node_info["display_name"] == "Beacon2 Bracket"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == (
        "Query Beacon genomic variations by sequence ranges for both start and end positions."
    )
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_bracket_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search bracket" in node_info["search_aliases"]
    assert node_info["version"] == "2.2.4+galaxy0"
    assert node_info["input"]["required"]["start_minimum"][0] == "INT"
    assert node_info["input"]["required"]["start_maximum"][0] == "INT"
    assert node_info["input"]["required"]["end_minimum"][0] == "INT"
    assert node_info["input"]["required"]["end_maximum"][0] == "INT"
    assert node_info["input"]["optional"]["referenceName"][1]["default"] == ""
    assert node_info["input"]["optional"]["variantType"][1]["default"] == ""


def test_beacon2_bracket_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_bracket")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "start_minimum": 12345,
            "start_maximum": 67890,
            "end_minimum": 12350,
            "end_maximum": 67900,
            "variantType": "SNV",
            "referenceName": "chr4",
            "output": "/work/beacon2_bracket",
        }
    ) == (
        "mkdir -p /work/beacon2_bracket && "
        "cat > /work/beacon2_bracket/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search bracket --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_bracket/beacon2_db_auth.json --start-minimum 12345 --start-maximum 67890 "
        "--end-minimum 12350 --end-maximum 67900 --variantType SNV --referenceName chr4 "
        "> /work/beacon2_bracket/bracket_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_bracket" / "bracket_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) == "start_minimum is required"
    assert node_class.VALIDATE_INPUTS(
        {
            "database": "beacon",
            "collection": "test",
            "start_minimum": 12345,
            "start_maximum": 67890,
            "end_minimum": 12350,
            "end_maximum": 67900,
            "db_port": "bad",
        }
    ) == "db_port must be an integer"
    assert node_class.VALIDATE_INPUTS(
        {
            "database": "beacon",
            "collection": "test",
            "start_minimum": 12345,
            "start_maximum": 67890,
            "end_minimum": 12350,
            "end_maximum": 67900,
        }
    ) is True


def test_beacon2_cnv_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_cnv"]

    assert node_info["display_name"] == "Beacon2 CNV"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == (
        "Query copy number variants from the Beacon genomicVariations collection with optional overlap filters."
    )
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_cnv_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search cnv" in node_info["search_aliases"]
    assert node_info["version"] == "2.2.4+galaxy0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["optional"]["start"][0] == "INT"
    assert node_info["input"]["optional"]["end"][0] == "INT"
    assert node_info["input"]["optional"]["variantStateId"][1]["options"] == [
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


def test_beacon2_cnv_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_cnv")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "chromosome": "17",
            "start": 43044295,
            "end": 43170245,
            "primarySite": "breast",
            "diseaseType": "adnexal and skin appendage neoplasms",
            "gene": "BRCA1",
            "variantStateId": "EFO:0030068",
            "output": "/work/beacon2_cnv",
        }
    ) == (
        "mkdir -p /work/beacon2_cnv && "
        "cat > /work/beacon2_cnv/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search cnv --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config /work/beacon2_cnv/beacon2_db_auth.json "
        "--start 43044295 --end 43170245 --chromosome 17 --variantStateId EFO:0030068 "
        "--primarySite breast --diseaseType 'adnexal and skin appendage neoplasms' --gene BRCA1 "
        "> /work/beacon2_cnv/cnv_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_cnv" / "cnv_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "start": "bad"}) == (
        "start must be an integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {"database": "beacon", "collection": "test", "variantStateId": "EFO:9999999"}
    ) == (
        "variantStateId must be one of: , EFO:0030070, EFO:0030071, EFO:0030072, EFO:0030073, "
        "EFO:0030067, EFO:0030068, EFO:0020073, EFO:0030069"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "start": 43044295}) is True


def test_beacon2_cohorts_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_cohorts"]

    assert node_info["display_name"] == "Beacon2 Cohorts"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == (
        "Query the cohorts collection in a Beacon database for populations or groups sharing common attributes."
    )
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_cohorts_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search cohorts" in node_info["search_aliases"]
    assert node_info["version"] == "1.0.0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["optional"]["cohortDataTypes"][1]["default"] == ""
    assert node_info["input"]["optional"]["cohortSize"][0] == "INT"
    assert node_info["input"]["optional"]["genders"][1]["options"] == ["", "male", "female"]


def test_beacon2_cohorts_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_cohorts")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "cohortDataTypes": "demographic data",
            "cohortDesign": "longitudinal study design",
            "cohortSize": 42,
            "identification": "cohort0001",
            "cohortType": "study-defined",
            "genders": "female",
            "name": "GIAB cohort",
            "output": "/work/beacon2_cohorts",
        }
    ) == (
        "mkdir -p /work/beacon2_cohorts && "
        "cat > /work/beacon2_cohorts/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search cohorts --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_cohorts/beacon2_db_auth.json --cohortDataTypes 'demographic data' "
        "--cohortDesign 'longitudinal study design' --cohortSize 42 --identification cohort0001 "
        "--cohortType study-defined --genders female --name 'GIAB cohort' "
        "> /work/beacon2_cohorts/cohorts_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_cohorts" / "cohorts_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "cohortSize": "bad"}) == (
        "cohortSize must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "genders": "unknown"}) == (
        "genders must be one of: , male, female"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) is True


def test_beacon2_datasets_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_datasets"]

    assert node_info["display_name"] == "Beacon2 Datasets"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == (
        "Query the datasets collection in a Beacon database for repositories containing variants or individuals."
    )
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_datasets_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search datasets" in node_info["search_aliases"]
    assert node_info["version"] == "1.0.0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["optional"]["dataUseConditions"][1]["default"] == ""
    assert node_info["input"]["optional"]["ontologyModifiers"][1]["default"] == ""
    assert node_info["input"]["optional"]["identification"][1]["default"] == ""
    assert node_info["input"]["optional"]["name"][1]["default"] == ""


def test_beacon2_datasets_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_datasets")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "dataUseConditions": "disease specific research",
            "ontologyModifiers": "coronary artery disease",
            "identification": "refvar-66bf2f5ead2a4a766ce987ee",
            "name": "The Genome in a Bottle Consortium (GIAB)",
            "output": "/work/beacon2_datasets",
        }
    ) == (
        "mkdir -p /work/beacon2_datasets && "
        "cat > /work/beacon2_datasets/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search datasets --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_datasets/beacon2_db_auth.json --dataUseConditions 'disease specific research' "
        "--ontologyModifiers 'coronary artery disease' --identification refvar-66bf2f5ead2a4a766ce987ee "
        "--name 'The Genome in a Bottle Consortium (GIAB)' "
        "> /work/beacon2_datasets/datasets_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_datasets" / "datasets_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "db_port": "bad"}) == (
        "db_port must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) is True


def test_beacon2_gene_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_gene"]

    assert node_info["display_name"] == "Beacon2 Gene"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == "Query Beacon genomic variants by HGNC gene symbol."
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_gene_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search gene" in node_info["search_aliases"]
    assert node_info["version"] == "2.2.4+galaxy0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["required"]["geneId"][0] == "STRING"
    assert node_info["input"]["optional"]["alternateBases"][1]["default"] == ""
    assert node_info["input"]["optional"]["variantType"][1]["default"] == ""
    assert node_info["input"]["optional"]["aminoacidChange"][1]["default"] == ""
    assert node_info["input"]["optional"]["variantMinLength"][0] == "INT"
    assert node_info["input"]["optional"]["variantMaxLength"][0] == "INT"


def test_beacon2_gene_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_gene")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "geneId": "BRCA1",
            "alternateBases": "A",
            "variantType": "SNV",
            "aminoacidChange": "p.Val600Glu",
            "variantMinLength": 4,
            "variantMaxLength": 8,
            "output": "/work/beacon2_gene",
        }
    ) == (
        "mkdir -p /work/beacon2_gene && "
        "cat > /work/beacon2_gene/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search gene --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_gene/beacon2_db_auth.json --geneId BRCA1 --alternateBases A "
        "--variantType SNV --aminoacidChange p.Val600Glu --variantMinLength 4 "
        "--variantMaxLength 8 > /work/beacon2_gene/gene_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_gene" / "gene_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) == "geneId is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "geneId": "BRCA1", "db_port": "bad"}) == (
        "db_port must be an integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {"database": "beacon", "collection": "test", "geneId": "BRCA1", "variantMinLength": "bad"}
    ) == "variantMinLength must be an integer"
    assert node_class.VALIDATE_INPUTS(
        {"database": "beacon", "collection": "test", "geneId": "BRCA1", "variantMaxLength": "bad"}
    ) == "variantMaxLength must be an integer"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "geneId": "BRCA1"}) is True


def test_beacon2_import_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_import"]

    assert node_info["display_name"] == "Beacon2 Import"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == "Import a Beacon JSON document into a Beacon MongoDB collection."
    assert node_info["output"] == ["TEXT"]
    assert node_info["output_name"] == ["out_logs"]
    assert node_info["required_executables"] == ["beacon2-import"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-import" in node_info["search_aliases"]
    assert node_info["version"] == "2.2.4+galaxy0"
    assert node_info["input"]["required"]["input_json_file"][0] == "JSON"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["optional"]["clearAll"][0] == "BOOLEAN"
    assert node_info["input"]["optional"]["clearAll"][1]["default"] is False
    assert node_info["input"]["optional"]["clearColl"][0] == "BOOLEAN"
    assert node_info["input"]["optional"]["removeCollection"][1]["default"] == ""


def test_beacon2_import_renders_import_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_import")

    command = node_class.render_command(
        {
            "input_json_file": "HG00096.json",
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "clearAll": True,
            "clearColl": True,
            "removeCollection": "genomicVariations",
            "db_auth_source": "admin",
            "db_user": "root",
            "db_password": "secret",
            "output": "/work/beacon2_import",
        }
    )
    assert command.startswith(
        "mkdir -p /work/beacon2_import && ln -s HG00096.json /work/beacon2_import/input.json && umask 077"
    )
    assert "trap 'rm -f /work/beacon2_import/.beacon2_db_auth.json' EXIT" in command
    assert '"db_password": "secret"' in command
    assert "--db-auth-config /work/beacon2_import/.beacon2_db_auth.json" in command
    assert command.endswith(
        "--clearAll --clearColl --removeCollection genomicVariations > /work/beacon2_import/logs.txt"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_import" / "logs.txt",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_json_file is required"
    assert node_class.VALIDATE_INPUTS({"input_json_file": "HG00096.json"}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"input_json_file": "HG00096.json", "database": "beacon"}) == "collection is required"
    valid = {
        "input_json_file": "HG00096.json",
        "database": "beacon",
        "collection": "test",
        "db_auth_source": "admin",
        "db_user": "root",
        "db_password": "secret",
    }
    assert node_class.VALIDATE_INPUTS(
        {"input_json_file": "HG00096.json", "database": "beacon", "collection": "test"}
    ) == "db_auth_source is required directly or through a configured credential"
    assert node_class.VALIDATE_INPUTS(
        {**valid, "db_port": "bad"}
    ) == "db_port must be an integer"
    assert node_class.VALIDATE_INPUTS(
        {**valid, "clearColl": True}
    ) == "removeCollection is required when clearColl is enabled"
    assert node_class.VALIDATE_INPUTS(valid) is True


def test_beacon2_individuals_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_individuals"]

    assert node_info["display_name"] == "Beacon2 Individuals"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == (
        "Query the individuals collection in a Beacon database for patients or healthy controls."
    )
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_individuals_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search individuals" in node_info["search_aliases"]
    assert node_info["version"] == "1.0.0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["optional"]["familyHistory"][1]["options"] == ["", "true", "false"]
    assert node_info["input"]["optional"]["sex"][1]["options"] == ["", "male", "female"]
    assert node_info["input"]["optional"]["geographicOrigin"][1]["default"] == ""
    assert node_info["input"]["optional"]["diseaseCode"][1]["default"] == ""
    assert node_info["input"]["optional"]["assayCode"][1]["default"] == ""


def test_beacon2_individuals_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_individuals")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "ageGroup": "Adult 18-65 Years Old",
            "diseaseCode": "intolerance",
            "familyHistory": "true",
            "severity": "Profound",
            "stage": "acute onset",
            "ethnicity": "Han Chinese",
            "geographicOrigin": "United States of America",
            "identification": "refvar-668fd04e32491a13d36d3a46",
            "assayCode": "Platelets [#/volume] in Blood",
            "sex": "male",
            "output": "/work/beacon2_individuals",
        }
    ) == (
        "mkdir -p /work/beacon2_individuals && "
        "cat > /work/beacon2_individuals/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search individuals --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_individuals/beacon2_db_auth.json --ageGroup 'Adult 18-65 Years Old' "
        "--diseaseCode intolerance --familyHistory true --severity Profound --stage 'acute onset' "
        "--ethnicity 'Han Chinese' --geographicOrigin 'United States of America' "
        "--identification refvar-668fd04e32491a13d36d3a46 --assayCode 'Platelets [#/volume] in Blood' "
        "--sex male > /work/beacon2_individuals/individuals_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_individuals" / "individuals_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "db_port": "bad"}) == (
        "db_port must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "familyHistory": "unknown"}) == (
        "familyHistory must be one of: , true, false"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "sex": "unknown"}) == (
        "sex must be one of: , male, female"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) is True


def test_beacon2_range_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_range"]

    assert node_info["display_name"] == "Beacon2 Range"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == "Query Beacon genomic variants overlapping a start and end position range."
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_ranged_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search range" in node_info["search_aliases"]
    assert node_info["version"] == "2.2.4+galaxy0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["required"]["start"][0] == "INT"
    assert node_info["input"]["required"]["end"][0] == "INT"
    assert node_info["input"]["optional"]["referenceName"][1]["default"] == ""
    assert node_info["input"]["optional"]["alternateBases"][1]["default"] == ""
    assert node_info["input"]["optional"]["variantMinLength"][0] == "INT"
    assert node_info["input"]["optional"]["variantMaxLength"][0] == "INT"


def test_beacon2_range_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_range")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "start": 12345,
            "end": 67900,
            "referenceName": "chr1",
            "alternateBases": "A",
            "variantType": "SNV",
            "aminoacidChange": "p.Val600Glu",
            "variantMinLength": 4,
            "variantMaxLength": 8,
            "output": "/work/beacon2_range",
        }
    ) == (
        "mkdir -p /work/beacon2_range && "
        "cat > /work/beacon2_range/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search range --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_range/beacon2_db_auth.json --start 12345 --end 67900 --referenceName chr1 "
        "--alternateBases A --variantType SNV --aminoacidChange p.Val600Glu --variantMinLength 4 "
        "--variantMaxLength 8 > /work/beacon2_range/ranged_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_range" / "ranged_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) == "start is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "start": "bad", "end": 67900}) == (
        "start must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "start": 12345}) == (
        "end is required"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "start": 12345, "end": "bad"}) == (
        "end must be an integer"
    )
    assert node_class.VALIDATE_INPUTS(
        {"database": "beacon", "collection": "test", "start": 12345, "end": 67900, "variantMinLength": "bad"}
    ) == "variantMinLength must be an integer"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "start": 12345, "end": 67900}) is True


def test_beacon2_runs_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_runs"]

    assert node_info["display_name"] == "Beacon2 Runs"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == (
        "Query the runs collection in a Beacon database for sequencing and library preparation metadata."
    )
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_runs_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search runs" in node_info["search_aliases"]
    assert node_info["version"] == "1.0.0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["optional"]["platform"][1]["default"] == ""
    assert node_info["input"]["optional"]["platformModel"][1]["default"] == ""
    assert node_info["input"]["optional"]["librarySource"][1]["default"] == ""
    assert node_info["input"]["optional"]["libraryLayout"][1]["default"] == ""


def test_beacon2_runs_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_runs")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "identification": "run0001",
            "individualId": "TCGA-AO-A0JJ",
            "libraryLayout": "PAIRED",
            "librarySelection": "LD-PCR",
            "librarySource": "KAPA library quantification kit",
            "libraryStrategy": "WGS",
            "platform": "Illumina ",
            "platformModel": "2017-04-30",
            "runDate": "2017-04-30",
            "output": "/work/beacon2_runs",
        }
    ) == (
        "mkdir -p /work/beacon2_runs && "
        "cat > /work/beacon2_runs/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search runs --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_runs/beacon2_db_auth.json --identification run0001 --individualId TCGA-AO-A0JJ "
        "--libraryLayout PAIRED --librarySelection LD-PCR --librarySource 'KAPA library quantification kit' "
        "--libraryStrategy WGS --platform 'Illumina ' --platformModel 2017-04-30 --runDate 2017-04-30 "
        "> /work/beacon2_runs/runs_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_runs" / "runs_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test", "db_port": "bad"}) == (
        "db_port must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) is True


def test_beacon2_sequence_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["beacon2_sequence"]

    assert node_info["display_name"] == "Beacon2 Sequence"
    assert node_info["category"] == "metadata"
    assert node_info["description"] == (
        "Query Beacon for the existence of a specified sequence at a genomic position."
    )
    assert node_info["output"] == ["JSON"]
    assert node_info["output_name"] == ["out_sequence_query"]
    assert node_info["required_executables"] == ["beacon2-search"]
    assert node_info["required_conda_packages"] == ["beacon2-import"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2-import"
    assert node_info["citation_dois"] == ["10.1002/humu.24369"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1002/humu.24369"]
    assert "Beacon v2" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "beacon2-search sequence" in node_info["search_aliases"]
    assert node_info["version"] == "2.2.4+galaxy0"
    assert node_info["input"]["required"]["database"][0] == "STRING"
    assert node_info["input"]["required"]["collection"][0] == "STRING"
    assert node_info["input"]["required"]["alternateBases"][0] == "STRING"
    assert node_info["input"]["required"]["referenceBases"][0] == "STRING"
    assert node_info["input"]["optional"]["referenceName"][1]["default"] == ""
    assert node_info["input"]["optional"]["start"][0] == "INT"
    assert node_info["input"]["optional"]["collectionIds"][1]["default"] == ""


def test_beacon2_sequence_renders_search_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_sequence")

    assert node_class.render_command(
        {
            "database": "beacon",
            "collection": "test",
            "db_host": "20.108.51.167",
            "alternateBases": "G",
            "referenceBases": "T",
            "referenceName": "chr2",
            "start": 100000,
            "collectionIds": "dataset0001",
            "output": "/work/beacon2_sequence",
        }
    ) == (
        "mkdir -p /work/beacon2_sequence && "
        "cat > /work/beacon2_sequence/beacon2_db_auth.json <<'JSON'\n"
        "{\n"
        '  "db_auth_source": "admin",\n'
        '  "db_user": "root",\n'
        '  "db_password": "example"\n'
        "}\n"
        "JSON\n"
        "beacon2-search sequence --db-host 20.108.51.167 --db-port 27017 --database beacon "
        "--collection test --advance-connection --db-auth-config "
        "/work/beacon2_sequence/beacon2_db_auth.json --alternateBases G --referenceBases T "
        "--referenceName chr2 --start 100000 --collectionIds dataset0001 "
        "> /work/beacon2_sequence/sequenced_query_findings.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_sequence" / "sequenced_query_findings.json",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "database is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon"}) == "collection is required"
    assert node_class.VALIDATE_INPUTS({"database": "beacon", "collection": "test"}) == "alternateBases is required"
    assert node_class.VALIDATE_INPUTS(
        {"database": "beacon", "collection": "test", "alternateBases": "G"}
    ) == "referenceBases is required"
    assert node_class.VALIDATE_INPUTS(
        {"database": "beacon", "collection": "test", "alternateBases": "G", "referenceBases": "T", "start": "bad"}
    ) == "start must be an integer"
    assert node_class.VALIDATE_INPUTS(
        {"database": "beacon", "collection": "test", "alternateBases": "G", "referenceBases": "T"}
    ) is True


def test_beacon2_nodes_expose_galaxy_metadata_inputs_outputs_and_citation() -> None:
    object_info = shared_builtin_registry().object_info()

    csv2xlsx = object_info["beacon2_csv2xlsx"]
    assert csv2xlsx["display_name"] == "Beacon2 CSV2XLSX"
    assert csv2xlsx["category"] == "metadata"
    assert csv2xlsx["description"] == "Convert Beacon v2 Model CSV files into a multi-sheet XLSX template."
    assert csv2xlsx["output"] == ["XLSX"]
    assert csv2xlsx["output_name"] == ["Beacon_v2_Models_template"]
    assert csv2xlsx["required_executables"] == ["csv2xlsx"]
    assert csv2xlsx["required_conda_packages"] == ["beacon2-ri-tools", "gzip"]
    assert csv2xlsx["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/beacon2"
    assert csv2xlsx["citation_dois"] == ["10.1093/bioinformatics/btac568"]
    assert csv2xlsx["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btac568"]
    assert "Beacon v2" in csv2xlsx["citation_text"]
    assert "BioNodulo builtin" in csv2xlsx["search_aliases"]
    assert "Beacon v2 Models" in csv2xlsx["search_aliases"]
    assert csv2xlsx["input"]["required"]["csvs"][0] == "CSV"
    assert csv2xlsx["input"]["required"]["csvs"][1]["multiple"] is True

    pxf2bff = object_info["beacon2_pxf2bff"]
    assert pxf2bff["display_name"] == "Beacon2 PXF2BFF"
    assert pxf2bff["category"] == "metadata"
    assert pxf2bff["description"] == "Combine Phenopacket JSON files into Beacon Friendly Format JSON."
    assert pxf2bff["output"] == ["JSON"]
    assert pxf2bff["output_name"] == ["BFF_JSON_File"]
    assert pxf2bff["required_executables"] == ["pxf2bff"]
    assert pxf2bff["required_conda_packages"] == ["beacon2-ri-tools", "gzip"]
    assert pxf2bff["citation_dois"] == ["10.1093/bioinformatics/btac568"]
    assert pxf2bff["input"]["required"]["input"][0] == "JSON"
    assert pxf2bff["input"]["required"]["input"][1]["multiple"] is True

    vcf2bff = object_info["beacon2_vcf2bff"]
    assert vcf2bff["display_name"] == "Beacon2 VCF2BFF"
    assert vcf2bff["category"] == "variant"
    assert vcf2bff["description"] == "Convert annotated VCF files to Beacon v2 genomic variations JSON."
    assert vcf2bff["output"] == ["JSON"]
    assert vcf2bff["output_name"] == ["genomicVariationsVcf"]
    assert vcf2bff["required_executables"] == ["vcf2bff.pl", "python"]
    assert vcf2bff["required_conda_packages"] == ["beacon2-ri-tools", "gzip"]
    assert vcf2bff["citation_dois"] == ["10.1093/bioinformatics/btac568"]
    assert vcf2bff["input"]["required"]["input"][0] == "FILE"
    assert vcf2bff["input"]["optional"]["format"][1]["default"] == "bff"
    assert vcf2bff["input"]["optional"]["format"][1]["options"] == ["bff"]


def test_beacon2_csv2xlsx_renders_symlinked_csv_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_csv2xlsx")

    assert node_class.render_command(
        {
            "csvs": ["data/analyses.csv", "data/genomic variations.csv", "data/runs?.csv"],
            "element_identifiers": ["analyses.csv", "genomic variations.csv", "runs?.csv"],
            "output": "/work/beacon2_csv2xlsx",
        }
    ) == (
        "ln -s data/analyses.csv /work/beacon2_csv2xlsx/analyses.csv && "
        "ln -s 'data/genomic variations.csv' /work/beacon2_csv2xlsx/genomic_variations.csv && "
        "ln -s 'data/runs?.csv' /work/beacon2_csv2xlsx/runs_.csv && "
        "csv2xlsx /work/beacon2_csv2xlsx/analyses.csv "
        "/work/beacon2_csv2xlsx/genomic_variations.csv /work/beacon2_csv2xlsx/runs_.csv "
        "-o /work/beacon2_csv2xlsx/Beacon-v2-Models_template.xlsx"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_csv2xlsx" / "Beacon-v2-Models_template.xlsx",
    ]


def test_beacon2_pxf2bff_renders_symlinked_phenopacket_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_pxf2bff")

    assert node_class.render_command(
        {
            "input": ["phenopackets/EGAF00005572750.json", "phenopackets/case two.json"],
            "element_identifiers": ["EGAF00005572750.json", "case two.json"],
            "output": "/work/beacon2_pxf2bff",
        }
    ) == (
        "ln -s phenopackets/EGAF00005572750.json /work/beacon2_pxf2bff/EGAF00005572750.json && "
        "ln -s 'phenopackets/case two.json' /work/beacon2_pxf2bff/case_two.json && "
        "pxf2bff -i /work/beacon2_pxf2bff/EGAF00005572750.json "
        "-i /work/beacon2_pxf2bff/case_two.json -o /work/beacon2_pxf2bff"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_pxf2bff" / "individuals.json",
    ]


def test_beacon2_vcf2bff_renders_vcf_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("beacon2_vcf2bff")

    command = node_class.render_command(
        {
            "input": "variants/test.vcf.gz",
            "format": "bff",
            "dataset_id": "beacon",
            "genome": "hg19",
            "output": "/work/beacon2_vcf2bff",
        }
    )
    assert command.startswith(
        "ln -s variants/test.vcf.gz /work/beacon2_vcf2bff/sample.vcf.gz && "
        "vcf2bff.pl --input /work/beacon2_vcf2bff/sample.vcf.gz --format bff --project-dir ."
    )
    assert "canonicalize_vcf2bff.py" in command
    assert command.endswith(
        "/work/beacon2_vcf2bff/genomicVariationsVcf.json.gz "
        "/work/beacon2_vcf2bff/genomicVariationsVcf.json"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "beacon2_vcf2bff" / "genomicVariationsVcf.json",
    ]


def test_beacon2_nodes_validate_required_and_option_inputs() -> None:
    csv2xlsx = _node_class("beacon2_csv2xlsx")
    pxf2bff = _node_class("beacon2_pxf2bff")
    vcf2bff = _node_class("beacon2_vcf2bff")

    assert csv2xlsx.VALIDATE_INPUTS({}) == "at least one CSV file is required"
    assert csv2xlsx.VALIDATE_INPUTS({"csvs": ["analyses.csv"]}) is True
    assert pxf2bff.VALIDATE_INPUTS({}) == "at least one Phenopacket JSON file is required"
    assert pxf2bff.VALIDATE_INPUTS({"input": ["EGAF00005572750.json"]}) is True
    assert vcf2bff.VALIDATE_INPUTS({}) == "input VCF.GZ is required"
    assert vcf2bff.VALIDATE_INPUTS({"input": "test.vcf.gz", "format": "bad"}) == (
        "format must be bff because hash/json modes do not produce the declared JSON artifact"
    )
    assert vcf2bff.VALIDATE_INPUTS({"input": "test.vcf.gz", "dataset_id": "beacon", "genome": "hg19"}) is True
