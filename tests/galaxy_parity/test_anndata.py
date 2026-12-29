from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from bionodulo.core.paths import script_folder_made
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class, _script_in_its_own_folder
from tests.support.builtin_registry import shared_builtin_registry


def test_anndata_export_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["anndata_export"]

    assert node_info["display_name"] == "Export AnnData"
    assert node_info["category"] == "single_cell"
    assert node_info["description"] == "Export an AnnData H5AD matrix and annotations to tabular files."
    assert node_info["output"] == ["TSV", "TSV", "TSV", "TSV", "TSV"]
    assert node_info["output_name"] == ["tabular_x", "tabular_obs", "tabular_obsm", "tabular_var", "tabular_varm"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["anndata", "scanpy", "loompy", "pandas"]
    assert node_info["documentation_url"] == "https://anndata.readthedocs.io/en/latest/generated/anndata.AnnData.write_csvs.html"
    assert node_info["citation_dois"] == ["10.1186/s13059-017-1382-0"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1186/s13059-017-1382-0"]
    assert "AnnData" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Galaxy" not in node_info["search_aliases"]
    assert "write_csvs" in node_info["search_aliases"]
    assert node_info["version"] == "0.11.4+galaxy3"
    assert node_info["input"]["required"]["input"][0] == "H5AD"


def test_anndata_export_renders_generated_script_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("anndata_export")

    command = node_class.render_command(
        {
            "input": "single cell matrix.h5ad",
            "output": "/work/anndata_export",
        }
    )
    assert command == (
        "mkdir -p /work/anndata_export && cd /work/anndata_export && "
        f"{script_folder_made('anndata_export')}"
        "cat > \"$script_folder/anndata_export.py\" <<'PY' && "
        'PYTHONSAFEPATH=1 python "$script_folder/anndata_export.py"\n'
        "import anndata as ad\n"
        "adata = ad.read_h5ad('single cell matrix.h5ad')\n"
        "adata.write_csvs('.', sep=\"\\t\", skip_data=False)\n"
        "PY"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "anndata_export" / "X.csv",
        tmp_path / "anndata_export" / "obs.csv",
        tmp_path / "anndata_export" / "obsm.csv",
        tmp_path / "anndata_export" / "var.csv",
        tmp_path / "anndata_export" / "varm.csv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "krumsiek11.h5ad"}) is True


def test_anndata_import_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["anndata_import"]

    assert node_info["display_name"] == "Import Anndata"
    assert node_info["category"] == "single_cell"
    assert node_info["description"] == "Create an AnnData H5AD object from loom, tabular, 10x, MTX, UMI-tools, or annotated matrix inputs."
    assert node_info["output"] == ["H5AD"]
    assert node_info["output_name"] == ["anndata"]
    assert node_info["required_executables"] == ["python", "gzip"]
    assert node_info["required_conda_packages"] == ["anndata", "scanpy", "loompy", "pandas"]
    assert node_info["documentation_url"] == "https://anndata.readthedocs.io/en/latest/generated/anndata.AnnData.html"
    assert node_info["citation_dois"] == ["10.1186/s13059-017-1382-0"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1186/s13059-017-1382-0"]
    assert "AnnData" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "read_10x_mtx" in node_info["search_aliases"]
    assert node_info["version"] == "0.11.4+galaxy3"
    assert node_info["input"]["optional"]["adata_format"][1]["default"] == "loom"
    assert node_info["input"]["optional"]["adata_format"][1]["options"] == [
        "loom",
        "tabular",
        "10x_h5",
        "mtx",
        "umi_tools",
        "custom",
    ]
    assert node_info["input"]["optional"]["tenx_use"][1]["options"] == ["no", "legacy_10x", "v3_10x"]


def test_anndata_import_renders_tabular_csv_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("anndata_import")

    command = node_class.render_command(
        {
            "adata_format": "tabular",
            "input": "cell counts.csv",
            "delimiter": ",",
            "first_column_names": True,
            "output": "/work/anndata_import",
        }
    )
    assert command == _script_in_its_own_folder(
        "mkdir -p /work/anndata_import && cd /work/anndata_import && cat > anndata_import.py <<'PY'\n"
        "import anndata as ad\n"
        "from scipy.sparse import csr_matrix\n"
        "adata = ad.read_csv('cell counts.csv', delimiter=',', first_column_names=True)\n"
        "adata.X = csr_matrix(adata.X)\n"
        "adata.write('anndata.h5ad', compression='gzip')\n"
        "print(adata)\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python anndata_import.py"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "anndata_import" / "anndata.h5ad"]

    assert node_class.VALIDATE_INPUTS({}) == "input is required when adata_format is loom"
    assert node_class.VALIDATE_INPUTS({"adata_format": "bad", "input": "cells.loom"}) == (
        "adata_format must be one of: loom, tabular, 10x_h5, mtx, umi_tools, custom"
    )
    assert node_class.VALIDATE_INPUTS({"adata_format": "tabular", "input": "adata.tsv"}) is True


def test_anndata_import_renders_mtx_legacy_10x_and_umi_tools_commands() -> None:
    node_class = _node_class("anndata_import")

    assert node_class.render_command(
        {
            "adata_format": "mtx",
            "matrix": "matrix.mtx",
            "tenx_use": "legacy_10x",
            "genes": "genes.tsv",
            "barcodes": "barcodes.tsv",
            "var_names": "gene_symbols",
            "make_unique": True,
            "gex_only": True,
            "output": "/work/anndata_import",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/anndata_import && cd /work/anndata_import && mkdir -p mtx && cp matrix.mtx mtx/matrix.mtx && "
        "cp genes.tsv mtx/genes.tsv && cp barcodes.tsv mtx/barcodes.tsv && cat > anndata_import.py <<'PY'\n"
        "import anndata as ad\n"
        "import scanpy as sc\n"
        "adata = sc.read_10x_mtx('mtx', var_names='gene_symbols', make_unique=True, cache=False, gex_only=True)\n"
        "adata.write('anndata.h5ad', compression='gzip')\n"
        "print(adata)\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python anndata_import.py"
    )
    assert node_class.render_command(
        {
            "adata_format": "umi_tools",
            "input": "umi tools.tsv",
            "output": "/work/anndata_import",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/anndata_import && cd /work/anndata_import && gzip -c 'umi tools.tsv' > umi_tools_input.gz && "
        "cat > anndata_import.py <<'PY'\n"
        "import anndata as ad\n"
        "adata = ad.read_umi_tools('umi_tools_input.gz')\n"
        "adata.write('anndata.h5ad', compression='gzip')\n"
        "print(adata)\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python anndata_import.py"
    )

    assert node_class.VALIDATE_INPUTS({"adata_format": "mtx"}) == "matrix is required when adata_format is mtx"
    assert node_class.VALIDATE_INPUTS({"adata_format": "mtx", "matrix": "matrix.mtx", "tenx_use": "bad"}) == (
        "tenx_use must be one of: no, legacy_10x, v3_10x"
    )
    assert node_class.VALIDATE_INPUTS(
        {"adata_format": "mtx", "matrix": "matrix.mtx", "tenx_use": "legacy_10x", "genes": "genes.tsv"}
    ) == "barcodes is required when tenx_use is legacy_10x"


def test_anndata_import_renders_custom_annotated_matrix_command_and_validates() -> None:
    node_class = _node_class("anndata_import")

    assert node_class.render_command(
        {
            "adata_format": "custom",
            "mtx": "counts.mtx",
            "obs": "cells.tsv",
            "var": "genes.tsv",
            "output": "/work/anndata_import",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/anndata_import && cd /work/anndata_import && cat > anndata_import.py <<'PY'\n"
        "import anndata as ad\n"
        "import pandas as pd\n"
        "adata = ad.read_mtx(filename='counts.mtx')\n"
        "adata = adata.transpose().copy()\n"
        "obs = pd.read_csv('cells.tsv', sep='\\t', index_col=0)\n"
        "var = pd.read_csv('genes.tsv', sep='\\t', index_col=0)\n"
        "if adata.shape[0] != obs.shape[0]:\n"
        "    raise ValueError(f\"Mismatch: adata has {adata.shape[0]} cells, but obs has {obs.shape[0]} rows.\")\n"
        "if adata.shape[1] != var.shape[0]:\n"
        "    raise ValueError(f\"Mismatch: adata has {adata.shape[1]} genes, but var has {var.shape[0]} rows.\")\n"
        "adata.obs = obs\n"
        "adata.var = var\n"
        "adata.write('anndata.h5ad', compression='gzip')\n"
        "print(adata)\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python anndata_import.py"
    )

    assert node_class.VALIDATE_INPUTS({"adata_format": "custom", "mtx": "counts.mtx", "obs": "cells.tsv"}) == (
        "var is required when adata_format is custom"
    )
    assert node_class.VALIDATE_INPUTS(
        {"adata_format": "custom", "mtx": "counts.mtx", "obs": "cells.tsv", "var": "genes.tsv"}
    ) is True


def test_anndata_inspect_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["anndata_inspect"]

    assert node_info["display_name"] == "Inspect AnnData"
    assert node_info["category"] == "single_cell"
    assert node_info["description"] == "Inspect AnnData H5AD matrices, annotations, embeddings, and unstructured analysis results."
    assert node_info["output"] == [
        "TXT",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "FILE",
        "FILE",
        "FILE",
        "FILE",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "DIRECTORY",
        "TSV",
        "TSV",
    ]
    assert node_info["output_name"][0:5] == ["general", "X", "obs", "var", "chunk_X"]
    assert "obsm_X_draw_graph" in node_info["output_name"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["anndata", "scanpy", "loompy", "pandas"]
    assert node_info["documentation_url"] == "https://anndata.readthedocs.io/en/latest/generated/anndata.AnnData.html"
    assert node_info["citation_dois"] == ["10.1186/s13059-017-1382-0"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1186/s13059-017-1382-0"]
    assert "AnnData" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "chunk_X" in node_info["search_aliases"]
    assert node_info["version"] == "0.11.4+galaxy3"
    assert node_info["input"]["required"]["input"][0] == "H5AD"
    assert node_info["input"]["optional"]["info"][1]["default"] == "general"
    assert node_info["input"]["optional"]["info"][1]["options"] == [
        "general",
        "obs",
        "var",
        "X",
        "chunk_X",
        "uns",
        "obsm",
        "varm",
    ]
    assert node_info["input"]["optional"]["uns_info"][1]["options"] == [
        "neighbors",
        "paga",
        "pca",
        "rank_genes_groups",
    ]


def test_anndata_inspect_renders_general_and_chunk_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("anndata_inspect")

    assert node_class.render_command(
        {
            "input": "single cell.h5ad",
            "info": "general",
            "output": "/work/anndata_inspect",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/anndata_inspect && cd /work/anndata_inspect && cat > anndata_inspect.py <<'PY'\n"
        "import anndata as ad\n"
        "import pandas as pd\n"
        "from scipy import io\n"
        "pd.options.display.precision = 15\n"
        "adata = ad.read_h5ad('single cell.h5ad', backed='r')\n"
        "with open('/work/anndata_inspect/general.txt', 'w', encoding='utf-8') as f:\n"
        "    print(adata, file=f)\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python anndata_inspect.py"
    )
    assert node_class.PLAN_OUTPUTS({"info": "general"}, tmp_path) == [
        tmp_path / "anndata_inspect" / "general.txt",
    ]

    assert node_class.render_command(
        {
            "input": "cells.h5ad",
            "info": "chunk_X",
            "chunk_info": "specified",
            "chunk_list": "3, 5,8",
            "output": "/work/anndata_inspect",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/anndata_inspect && cd /work/anndata_inspect && cat > anndata_inspect.py <<'PY'\n"
        "import anndata as ad\n"
        "import pandas as pd\n"
        "from scipy import io\n"
        "pd.options.display.precision = 15\n"
        "adata = ad.read_h5ad('cells.h5ad', backed='r')\n"
        "X = adata.chunk_X(select=[3, 5, 8])\n"
        "pd.DataFrame(X).to_csv('/work/anndata_inspect/chunk_X.tsv', sep='\\t')\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python anndata_inspect.py"
    )
    assert node_class.PLAN_OUTPUTS({"info": "chunk_X"}, tmp_path) == [
        tmp_path / "anndata_inspect" / "chunk_X.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "cells.h5ad", "info": "bad"}) == (
        "info must be one of: general, obs, var, X, chunk_X, uns, obsm, varm"
    )
    assert node_class.VALIDATE_INPUTS({"input": "cells.h5ad", "info": "chunk_X", "chunk_info": "bad"}) == (
        "chunk_info must be one of: random, specified"
    )
    assert node_class.VALIDATE_INPUTS({"input": "cells.h5ad", "info": "chunk_X", "chunk_info": "specified"}) == (
        "chunk_list is required when chunk_info is specified"
    )


def test_anndata_inspect_renders_uns_obsm_and_varm_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("anndata_inspect")

    assert node_class.render_command(
        {
            "input": "ranked.h5ad",
            "info": "uns",
            "uns_info": "rank_genes_groups",
            "output": "/work/anndata_inspect",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/anndata_inspect && cd /work/anndata_inspect && cat > anndata_inspect.py <<'PY'\n"
        "import anndata as ad\n"
        "import pandas as pd\n"
        "from scipy import io\n"
        "pd.options.display.precision = 15\n"
        "adata = ad.read_h5ad('ranked.h5ad', backed='r')\n"
        "pd.DataFrame(adata.uns['rank_genes_groups']['logfoldchanges']).to_csv('/work/anndata_inspect/uns_rank_genes_groups_logfoldchanges.tsv', sep='\\t', index=False)\n"
        "pd.DataFrame(adata.uns['rank_genes_groups']['names']).to_csv('/work/anndata_inspect/uns_rank_genes_groups_names.tsv', sep='\\t', index=False)\n"
        "pd.DataFrame(adata.uns['rank_genes_groups']['pvals']).to_csv('/work/anndata_inspect/uns_rank_genes_groups_pvals.tsv', sep='\\t', index=False)\n"
        "pd.DataFrame(adata.uns['rank_genes_groups']['pvals_adj']).to_csv('/work/anndata_inspect/uns_rank_genes_groups_pvals_adj.tsv', sep='\\t', index=False)\n"
        "pd.DataFrame(adata.uns['rank_genes_groups']['scores']).to_csv('/work/anndata_inspect/uns_rank_genes_groups_scores.tsv', sep='\\t', index=False)\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python anndata_inspect.py"
    )
    assert node_class.PLAN_OUTPUTS({"info": "uns", "uns_info": "rank_genes_groups"}, tmp_path) == [
        tmp_path / "anndata_inspect" / "uns_rank_genes_groups_names.tsv",
        tmp_path / "anndata_inspect" / "uns_rank_genes_groups_scores.tsv",
        tmp_path / "anndata_inspect" / "uns_rank_genes_groups_logfoldchanges.tsv",
        tmp_path / "anndata_inspect" / "uns_rank_genes_groups_pvals.tsv",
        tmp_path / "anndata_inspect" / "uns_rank_genes_groups_pvals_adj.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"info": "uns", "uns_info": "neighbors"}, tmp_path) == [
        tmp_path / "anndata_inspect" / "uns_neighbors_connectivities.mtx",
        tmp_path / "anndata_inspect" / "uns_neighbors_distances.mtx",
    ]

    assert node_class.render_command(
        {
            "input": "draw_graph.h5ad",
            "info": "obsm",
            "obsm_info": "X_draw_graph",
            "output": "/work/anndata_inspect",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/anndata_inspect && cd /work/anndata_inspect && mkdir -p /work/anndata_inspect/obsm_X_draw_graph && cat > anndata_inspect.py <<'PY'\n"
        "import anndata as ad\n"
        "import pandas as pd\n"
        "from scipy import io\n"
        "pd.options.display.precision = 15\n"
        "adata = ad.read_h5ad('draw_graph.h5ad', backed='r')\n"
        "for key in adata.obsm.keys():\n"
        "    if key.startswith('X_draw_graph'):\n"
        "        pd.DataFrame(adata.obsm[key]).to_csv(f'/work/anndata_inspect/obsm_X_draw_graph/{key}.tsv', sep='\\t', index=False)\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python anndata_inspect.py"
    )
    assert node_class.PLAN_OUTPUTS({"info": "obsm", "obsm_info": "X_draw_graph"}, tmp_path) == [
        tmp_path / "anndata_inspect" / "obsm_X_draw_graph",
    ]
    assert node_class.PLAN_OUTPUTS({"info": "varm", "varm_info": "PCs"}, tmp_path) == [
        tmp_path / "anndata_inspect" / "varm_PCs.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({"input": "cells.h5ad", "info": "uns", "uns_info": "bad"}) == (
        "uns_info must be one of: neighbors, paga, pca, rank_genes_groups"
    )
    assert node_class.VALIDATE_INPUTS({"input": "cells.h5ad", "info": "obsm", "obsm_info": "X_umap"}) is True


def test_anndata_manipulate_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["anndata_manipulate"]

    assert node_info["display_name"] == "Manipulate AnnData"
    assert node_info["category"] == "single_cell"
    assert node_info["description"] == "Manipulate AnnData H5AD objects by concatenating, renaming, annotating, copying, splitting, or transposing."
    assert node_info["output"] == ["H5AD", "DIRECTORY"]
    assert node_info["output_name"] == ["anndata", "output_h5ad_split"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["anndata", "scanpy", "loompy", "pandas"]
    assert node_info["documentation_url"] == "https://anndata.readthedocs.io/en/latest/generated/anndata.AnnData.html"
    assert node_info["citation_dois"] == ["10.1186/s13059-017-1382-0"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1186/s13059-017-1382-0"]
    assert "AnnData" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "split_on_obs" in node_info["search_aliases"]
    assert "copy_layers" in node_info["search_aliases"]
    assert node_info["version"] == "0.11.4+galaxy3"
    assert node_info["input"]["required"]["input"][0] == "H5AD"
    assert node_info["input"]["optional"]["function"][1]["default"] == "concatenate"
    assert node_info["input"]["optional"]["function"][1]["options"] == [
        "concatenate",
        "obs_names_make_unique",
        "var_names_make_unique",
        "rename_categories",
        "remove_keys",
        "flag_genes",
        "rename_obs",
        "rename_var",
        "strings_to_categoricals",
        "transpose",
        "add_annotation",
        "split_on_obs",
        "copy_obs",
        "copy_uns",
        "copy_embed",
        "copy_layers",
        "copy_X",
        "save_raw",
    ]
    assert node_info["input"]["optional"]["other_adatas"][1]["multiple"] is True
    assert node_info["input"]["optional"]["gene_flags"][0] == "JSON"
    assert node_info["input"]["optional"]["gene_flags"][1]["is_list"] is True
    assert node_info["input"]["optional"]["keys"][0] == "JSON"
    assert node_info["input"]["optional"]["keys"][1]["is_list"] is True


def test_anndata_manipulate_renders_concatenate_and_annotation_commands_outputs_and_validation(tmp_path: Path) -> None:
    import json

    node_class = _node_class("anndata_manipulate")
    # Rendered without preparation (a preview), the folder made for the script is not known yet.
    command = (
        "mkdir -p /work/anndata_manipulate && cd /work/anndata_manipulate && "
        "trap 'rm -rf -- .anndata_manipulate-XXXXXXXX' EXIT && "
        "PYTHONSAFEPATH=1 python .anndata_manipulate-XXXXXXXX/anndata_manipulate.py "
        ".anndata_manipulate-XXXXXXXX/anndata_manipulate.json"
    )
    header = (
        "import json\n"
        "import sys\n"
        "\n"
        "import anndata as ad\n"
        "\n"
        "with open(sys.argv[1], encoding='utf-8') as handle:\n"
        "    params = json.load(handle)\n"
        "adata = ad.read_h5ad(params['input'], backed='r')\n"
    )

    concatenate = {
        "input": "base cells.h5ad",
        "function": "concatenate",
        "other_adatas": ["batch 2.h5ad", "batch3.h5ad"],
        "join": "outer",
        "index_unique": "",
        "uns_merge": "same",
        "batch_key": "sample_batch",
        "output": "/work/anndata_manipulate",
    }
    assert node_class.render_command(concatenate) == command
    assert node_class.build_script(concatenate) == header + (
        "adata = adata.to_memory()\n"
        "others = [ad.read_h5ad(path, backed='r').to_memory() for path in params['other_adatas']]\n"
        "adata = adata.concatenate(\n"
        "    *others,\n"
        "    join=params['join'],\n"
        "    index_unique=params['index_unique'],\n"
        "    uns_merge=params['uns_merge'],\n"
        "    batch_key=params['batch_key'])\n"
        "adata.write('anndata.h5ad', compression='gzip')\n"
        "print(adata)\n"
    )
    assert node_class.build_params(concatenate) == {
        "input": "base cells.h5ad",
        "other_adatas": ["batch 2.h5ad", "batch3.h5ad"],
        "join": "outer",
        "index_unique": None,
        "uns_merge": "same",
        "batch_key": "sample_batch",
    }
    assert node_class.PLAN_OUTPUTS({"function": "concatenate"}, tmp_path) == [
        tmp_path / "anndata_manipulate" / "anndata.h5ad",
    ]

    annotation = {
        "input": "cells.h5ad",
        "function": "add_annotation",
        "var_obs": "obs",
        "new_annot": "obs_add_annotation.tabular",
        "output": "/work/anndata_manipulate",
    }
    assert node_class.render_command(annotation) == command
    assert node_class.build_script(annotation) == header + (
        "import pandas as pd\n"
        "extra_annot_t = pd.read_csv(params['new_annot'], sep='\\t').reset_index(drop=True)\n"
        "obs_index = adata.obs.index\n"
        "obs = pd.concat([adata.obs.reset_index(drop=True), extra_annot_t], axis=1)\n"
        "obs.index = obs_index\n"
        "adata.obs = obs\n"
        "adata.write('anndata.h5ad', compression='gzip')\n"
        "print(adata)\n"
    )
    assert node_class.build_params(annotation) == {"input": "cells.h5ad", "new_annot": "obs_add_annotation.tabular"}

    # PREPARE_EXECUTION writes both files into a folder made for them; the run starts the script with the values file.
    prepared = {**annotation, "output": str(tmp_path)}
    node_class.PREPARE_EXECUTION(prepared, [])
    folder = tmp_path / prepared["_script_folder"]
    assert sorted(path.name for path in folder.iterdir()) == ["anndata_manipulate.json", "anndata_manipulate.py"]
    assert not (tmp_path / "anndata_manipulate.py").exists()
    assert (folder / "anndata_manipulate.py").read_text(encoding="utf-8") == node_class.build_script(annotation)
    assert json.loads((folder / "anndata_manipulate.json").read_text(encoding="utf-8")) == node_class.build_params(
        annotation
    )

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "cells.h5ad", "function": "bad"}) == (
        "function must be one of: concatenate, obs_names_make_unique, var_names_make_unique, rename_categories, "
        "remove_keys, flag_genes, rename_obs, rename_var, strings_to_categoricals, transpose, add_annotation, "
        "split_on_obs, copy_obs, copy_uns, copy_embed, copy_layers, copy_X, save_raw"
    )
    assert node_class.VALIDATE_INPUTS({"input": "cells.h5ad", "function": "concatenate"}) == (
        "other_adatas is required when function is concatenate"
    )


@pytest.mark.parametrize(("join", "sent"), [(None, "inner"), ("-", "inner"), ("inner", "inner"), ("outer", "outer")])
def test_anndata_manipulate_concatenate_sends_a_join_anndata_knows(join: str | None, sent: str) -> None:
    node_class = _node_class("anndata_manipulate")
    default = node_class.INPUT_TYPES()["optional"]["join"][1]["default"]
    inputs = {"input": "a.h5ad", "function": "concatenate", "other_adatas": ["b.h5ad"], "join": join or default}

    assert node_class.VALIDATE_INPUTS(inputs) is True
    assert node_class.build_params(inputs)["join"] == sent
    # The make_unique functions keep their separator.
    assert node_class.build_params({"input": "a.h5ad", "function": "obs_names_make_unique", "join": "-"})["join"] == "-"


def test_anndata_manipulate_copy_x_replaces_the_matrix_in_memory_and_copies_to_a_layer() -> None:
    node_class = _node_class("anndata_manipulate")
    inputs = {"input": "a.h5ad", "function": "copy_X", "source_adata": "b.h5ad", "target_key": ""}

    assert (
        "adata = adata.to_memory()\n"
        "source_adata = ad.read_h5ad(params['source_adata'], backed='r')\n"
        "adata.X = source_adata.to_memory().X\n"
    ) in node_class.build_script(inputs)
    to_layer = node_class.build_script({**inputs, "target_key": "counts"})
    assert "adata.layers[params['target_key']] = source_adata.X\n" in to_layer
    assert "to_memory" not in to_layer


def test_anndata_manipulate_renders_rename_flag_copy_and_split_commands(tmp_path: Path) -> None:
    node_class = _node_class("anndata_manipulate")
    header = (
        "import json\n"
        "import sys\n"
        "\n"
        "import anndata as ad\n"
        "\n"
        "with open(sys.argv[1], encoding='utf-8') as handle:\n"
        "    params = json.load(handle)\n"
        "adata = ad.read_h5ad(params['input'], backed='r')\n"
    )
    footer = "adata.write('anndata.h5ad', compression='gzip')\nprint(adata)\n"

    rename = {
        "input": "cells.h5ad",
        "function": "rename_categories",
        "key": "cell_type",
        "categories": "ery, mk, mo, progenitor",
        "new_key": "yes",
        "key_name": "new_cell_type",
        "output": "/work/anndata_manipulate",
    }
    assert node_class.build_script(rename) == header + (
        "categories = params['categories']\n"
        "key = params['key']\n"
        "key_name = params['key_name']\n"
        "if key in adata.obs:\n"
        "    print('changing key in obs')\n"
        "    adata.obs[key_name] = adata.obs[key]\n"
        "    adata.rename_categories(key=key_name, categories=categories)\n"
        "elif key in adata.var:\n"
        "    print('changing key in var')\n"
        "    adata.var[key_name] = adata.var[key]\n"
        "    adata.rename_categories(key=key_name, categories=categories)\n"
        "else:\n"
        "    raise KeyError(f'{key} is neither an observation nor a variable annotation')\n"
    ) + footer
    assert node_class.build_params(rename) == {
        "input": "cells.h5ad",
        "key": "cell_type",
        "key_name": "new_cell_type",
        "categories": ["ery", "mk", "mo", "progenitor"],
    }

    flags = {
        "input": "genes.h5ad",
        "function": "flag_genes",
        "gene_flags": [
            {"startswith": "MT-", "col_out": "mito"},
            {"startswith": "ENSG", "col_in": "gene_ids", "col_out": "ensembl"},
        ],
        "output": "/work/anndata_manipulate",
    }
    assert node_class.build_script(flags) == header + (
        "for flag in params['gene_flags']:\n"
        "    if flag['col_in']:\n"
        "        k_cat = adata.var[flag['col_in']].str.startswith(flag['startswith'])\n"
        "    else:\n"
        "        k_cat = adata.var_names.str.startswith(flag['startswith'])\n"
        "    if k_cat.sum() > 0:\n"
        "        adata.var[flag['col_out']] = k_cat\n"
        "    else:\n"
        "        print('No genes starting with', flag['startswith'], 'found.')\n"
    ) + footer
    assert node_class.build_params(flags)["gene_flags"] == [
        {"startswith": "MT-", "col_in": "", "col_out": "mito"},
        {"startswith": "ENSG", "col_in": "gene_ids", "col_out": "ensembl"},
    ]

    layers = {
        "input": "target.h5ad",
        "function": "copy_layers",
        "source_adata": "source.h5ad",
        "keys": [
            {"source_key": "count", "target_key": "new_count"},
            {"source_key": "lognorm", "target_key": ""},
        ],
        "output": "/work/anndata_manipulate",
    }
    assert node_class.build_script(layers) == header + (
        "source_adata = ad.read_h5ad(params['source_adata'], backed='r')\n"
        "for row in params['keys']:\n"
        "    if row['source_key'] in source_adata.layers:\n"
        "        adata.layers[row['target_key']] = source_adata.layers[row['source_key']]\n"
        "    else:\n"
        "        print('Layer', row['source_key'], 'not found in source AnnData.')\n"
    ) + footer
    assert node_class.build_params(layers) == {
        "input": "target.h5ad",
        "source_adata": "source.h5ad",
        "keys": [
            {"source_key": "count", "target_key": "new_count"},
            {"source_key": "lognorm", "target_key": "lognorm"},
        ],
    }

    split = {
        "input": "cells.h5ad",
        "function": "split_on_obs",
        "key": "cell_type",
        "output": "/work/anndata_manipulate",
    }
    assert node_class.build_script(split) == header + (
        "import os\n"
        "adata = adata.to_memory()\n"
        "res_dir = 'output_split'\n"
        "os.makedirs(res_dir, exist_ok=True)\n"
        "for s, field_value in enumerate(adata.obs[params['key']].unique()):\n"
        "    ad_s = adata[adata.obs[params['key']] == field_value].copy()\n"
        "    ad_s.write(os.path.join(res_dir, f\"{params['file_stem']}_{s}.h5ad\"), compression='gzip')\n"
    )
    assert node_class.build_params(split) == {"input": "cells.h5ad", "key": "cell_type", "file_stem": "cell_type"}
    assert node_class.PLAN_OUTPUTS({"function": "split_on_obs"}, tmp_path) == [
        tmp_path / "anndata_manipulate" / "output_split",
    ]

    assert node_class.VALIDATE_INPUTS({"input": "cells.h5ad", "function": "flag_genes"}) == (
        "gene_flags is required when function is flag_genes"
    )
    assert node_class.VALIDATE_INPUTS({"input": "target.h5ad", "function": "copy_layers", "keys": [{"source_key": "count"}]}) == (
        "source_adata is required when function is copy_layers"
    )
    assert node_class.VALIDATE_INPUTS({"input": "cells.h5ad", "function": "split_on_obs", "key": "cell_type"}) is True


def test_anndata2ri_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["anndata2ri"]

    assert node_info["display_name"] == "anndata2ri"
    assert node_info["category"] == "single_cell"
    assert node_info["description"] == "Convert between AnnData and SingleCellExperiment objects."
    assert node_info["output"] == ["H5AD", "FILE"]
    assert node_info["output_name"] == ["output_anndata", "output_sce"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == [
        "anndata2ri",
        "anndata",
        "bioconductor-singlecellexperiment",
    ]
    assert node_info["documentation_url"] == "https://github.com/theislab/anndata2ri"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/theislab/anndata2ri"]
    assert "Convert between AnnData and SingleCellExperiment" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "SingleCellExperiment" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input_object"][0] == "FILE"
    assert node_info["input"]["optional"]["direction"][1]["default"] == "sce2anndata"
    assert node_info["input"]["optional"]["direction"][1]["options"] == ["sce2anndata", "anndata2sce"]
    assert node_info["input"]["optional"]["script_path"][1]["default"] == "anndata2ri.py"


def test_anndata2ri_renders_default_sce_to_anndata_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("anndata2ri")
    inputs = {
        "input_object": "krumsiek11.rds",
        "output": "/work/anndata2ri",
    }

    command = node_class.render_command(inputs)
    assert command.startswith(
        f"mkdir -p /work/anndata2ri && cd /work/anndata2ri && {script_folder_made('anndata2ri_convert')}"
    )
    assert "sce = ro.r('readRDS')('krumsiek11.rds')\n" in command
    assert "adata.write('outfile.h5ad', compression='gzip')\nPY" in command
    # The declared default and an empty value both mean the built-in conversion.
    for value in ("anndata2ri.py", "", None):
        assert node_class.render_command({**inputs, "script_path": value}) == command
    helper = _galaxy_helper(tmp_path, "anndata2ri.py") / "anndata2ri.py"
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        f"python {shlex.quote(str(helper))} sce2anndata krumsiek11.rds /work/anndata2ri/outfile.h5ad"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "anndata2ri" / "outfile.h5ad"]


def test_anndata2ri_renders_anndata_to_sce_command_with_quoted_paths(tmp_path: Path) -> None:
    node_class = _node_class("anndata2ri")
    helper = _galaxy_helper(tmp_path, "convert helper.py") / "convert helper.py"

    assert node_class.render_command(
        {
            "direction": "anndata2sce",
            "input_object": "single cell matrix.h5ad",
            "script_path": str(helper),
            "output": "/work/anndata2ri",
        }
    ) == (
        f"python {shlex.quote(str(helper))} anndata2sce "
        "'single cell matrix.h5ad' /work/anndata2ri/outfile.rds"
    )
    assert node_class.PLAN_OUTPUTS({"direction": "anndata2sce"}, tmp_path) == [
        tmp_path / "anndata2ri" / "outfile.rds",
    ]


def test_anndata2ri_validates_required_input_and_direction() -> None:
    node_class = _node_class("anndata2ri")

    assert node_class.VALIDATE_INPUTS({}) == "input_object is required"
    assert node_class.VALIDATE_INPUTS({"input_object": "cells.h5ad", "direction": "bad"}) == (
        "direction must be one of: sce2anndata, anndata2sce"
    )
    assert node_class.VALIDATE_INPUTS({"input_object": "cells.h5ad", "direction": "anndata2sce"}) is True
