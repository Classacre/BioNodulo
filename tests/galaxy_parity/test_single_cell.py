from __future__ import annotations

import gzip
import shlex
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.types import file_extension_for
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class, _script_in_its_own_folder
from tests.support.builtin_registry import shared_builtin_registry
from tests.test_node_working_folder_code import BASH, _in_a_shell, _stand_in_bin


def test_celltypist_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["celltypist"]

    assert node_info["display_name"] == "CellTypist"
    assert node_info["category"] == "single_cell"
    assert node_info["description"] == "Automated cell type annotation for scRNA-seq datasets."
    assert node_info["output"] == ["H5AD", "IMAGE", "PDF_REPORT", "IMAGE"]
    assert node_info["output_name"] == ["anndata_out", "out_png", "out_pdf", "out_svg"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["celltypist"]
    assert node_info["documentation_url"] == "https://www.celltypist.org/"
    assert node_info["citation_dois"] == ["10.1126/science.abl5197"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1126/science.abl5197"]
    assert "automated cell type annotation" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Immune_All_High_v1" in node_info["search_aliases"]
    assert node_info["version"] == "1.7.1+galaxy1"
    assert node_info["input"]["required"]["adata"][0] == "H5AD"
    assert node_info["input"]["optional"]["model_source"][1]["default"] == "cached"
    assert node_info["input"]["optional"]["model_source"][1]["options"] == ["cached", "history"]
    assert node_info["input"]["optional"]["history_model_select"][1]["options"] == ["select_model", "train_model"]
    assert node_info["input"]["optional"]["mode"][1]["options"] == ["best match", "prob match"]
    assert node_info["input"]["optional"]["p_thres"][1] == {"default": 0.5, "min": 0, "max": 1}
    assert node_info["input"]["optional"]["min_prop"][1] == {"default": 0, "min": 0, "max": 1}
    assert node_info["input"]["optional"]["dotplot_generate"][1]["options"] == ["no", "yes"]
    assert node_info["input"]["optional"]["dotplot_format"][1]["options"] == ["png", "pdf", "svg"]


def test_celltypist_renders_cached_model_png_dotplot_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("celltypist")

    command = node_class.render_command(
        {
            "adata": "demo 500 cells.h5ad",
            "cached_model": "Immune_All_High_v1",
            "majority_voting": True,
            "transpose_input": True,
            "mode": "best match",
            "p_thres": 0.5,
            "min_prop": 0.05,
            "dotplot_generate": "yes",
            "dotplot_reference": "cell_type",
            "dotplot_prediction": "majority_voting",
            "dotplot_format": "png",
            "output": "/work/celltypist",
        }
    )
    assert command == _script_in_its_own_folder(
        "mkdir -p /work/celltypist && cd /work/celltypist && cat > celltypist_annotate.py <<'PY'\n"
        "import scanpy as sc\n"
        "import celltypist\n"
        "from celltypist import models\n"
        "adata = sc.read_h5ad('demo 500 cells.h5ad')\n"
        "adata = adata.transpose()\n"
        "model = models.Model.load(model='Immune_All_High.pkl')\n"
        "predictions = celltypist.annotate(adata,\n"
        "                model=model,\n"
        "                majority_voting=True,\n"
        "                mode='best match',\n"
        "                p_thres=0.5,\n"
        "                min_prop=0.05)\n"
        "adata = predictions.to_adata()\n"
        "adata.write_h5ad('/work/celltypist/anndata.h5ad', compression='gzip')\n"
        "celltypist.dotplot(predictions, use_as_reference='cell_type', use_as_prediction='majority_voting', "
        "save='.png', show=None)\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python celltypist_annotate.py"
    )
    assert node_class.PLAN_OUTPUTS({"dotplot_generate": "yes", "dotplot_prediction": "majority_voting"}, tmp_path) == [
        tmp_path / "celltypist" / "anndata.h5ad",
        tmp_path / "celltypist" / "figures" / "CellTypist_dotplot_.png",
    ]


def test_celltypist_renders_history_model_without_dotplot_command(tmp_path: Path) -> None:
    node_class = _node_class("celltypist")

    assert node_class.render_command(
        {
            "adata": "demo.h5ad",
            "model_source": "history",
            "history_model_select": "select_model",
            "history_model": "Immune_All_Low.pkl",
            "mode": "prob match",
            "p_thres": 0.7,
            "min_prop": 0.01,
            "output": "/work/celltypist",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/celltypist && cd /work/celltypist && cat > celltypist_annotate.py <<'PY'\n"
        "import scanpy as sc\n"
        "import celltypist\n"
        "from celltypist import models\n"
        "adata = sc.read_h5ad('demo.h5ad')\n"
        "model = models.Model.load(model='Immune_All_Low.pkl')\n"
        "predictions = celltypist.annotate(adata,\n"
        "                model=model,\n"
        "                mode='prob match',\n"
        "                p_thres=0.7,\n"
        "                min_prop=0.01)\n"
        "adata = predictions.to_adata()\n"
        "adata.write_h5ad('/work/celltypist/anndata.h5ad', compression='gzip')\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python celltypist_annotate.py"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "celltypist" / "anndata.h5ad"]


def test_celltypist_renders_training_model_pdf_dotplot_command_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("celltypist")

    assert node_class.render_command(
        {
            "adata": "query.h5ad",
            "model_source": "history",
            "history_model_select": "train_model",
            "train_anndata": "training.h5ad",
            "labels": "cell_type",
            "batch_number": 12,
            "batch_size": 250,
            "epochs": 3,
            "feature_selection": True,
            "top_genes": 100,
            "mode": "prob match",
            "p_thres": 0.6,
            "min_prop": 0.02,
            "dotplot_generate": "yes",
            "dotplot_reference": "cell_type",
            "dotplot_prediction": "predicted_labels",
            "dotplot_format": "pdf",
            "output": "/work/celltypist",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/celltypist && cd /work/celltypist && cat > celltypist_annotate.py <<'PY'\n"
        "import scanpy as sc\n"
        "import celltypist\n"
        "from celltypist import models\n"
        "adata = sc.read_h5ad('query.h5ad')\n"
        "train_adata = sc.read_h5ad('training.h5ad')\n"
        "model = celltypist.train(X=train_adata,\n"
        "                    labels='cell_type',\n"
        "                    batch_number=12,\n"
        "                    batch_size=250,\n"
        "                    epochs=3,\n"
        "                    feature_selection=True,\n"
        "                    top_genes=100)\n"
        "predictions = celltypist.annotate(adata,\n"
        "                model=model,\n"
        "                mode='prob match',\n"
        "                p_thres=0.6,\n"
        "                min_prop=0.02)\n"
        "adata = predictions.to_adata()\n"
        "adata.write_h5ad('/work/celltypist/anndata.h5ad', compression='gzip')\n"
        "celltypist.dotplot(predictions, use_as_reference='cell_type', use_as_prediction='predicted_labels', "
        "save='.pdf', show=None)\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python celltypist_annotate.py"
    )
    assert node_class.PLAN_OUTPUTS(
        {"dotplot_generate": "yes", "dotplot_prediction": "predicted_labels", "dotplot_format": "pdf"},
        tmp_path,
    ) == [
        tmp_path / "celltypist" / "anndata.h5ad",
        tmp_path / "celltypist" / "figures" / "CellTypist_dotplot_.pdf",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "adata is required"
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "model_source": "bad"}) == (
        "model_source must be one of: cached, history"
    )
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "model_source": "cached", "cached_model": ""}) == (
        "cached_model is required when model_source is cached"
    )
    assert node_class.VALIDATE_INPUTS(
        {"adata": "query.h5ad", "model_source": "history", "history_model_select": "bad"}
    ) == "history_model_select must be one of: select_model, train_model"
    assert node_class.VALIDATE_INPUTS(
        {"adata": "query.h5ad", "model_source": "history", "history_model_select": "select_model"}
    ) == "history_model is required when history_model_select is select_model"
    assert node_class.VALIDATE_INPUTS(
        {"adata": "query.h5ad", "model_source": "history", "history_model_select": "train_model"}
    ) == "train_anndata is required when history_model_select is train_model"
    assert node_class.VALIDATE_INPUTS(
        {
            "adata": "query.h5ad",
            "model_source": "history",
            "history_model_select": "train_model",
            "train_anndata": "training.h5ad",
        }
    ) == "labels is required when history_model_select is train_model"
    assert node_class.VALIDATE_INPUTS(
        {
            "adata": "query.h5ad",
            "model_source": "history",
            "history_model_select": "train_model",
            "train_anndata": "training.h5ad",
            "labels": "cell-type",
        }
    ) == "labels must match [0-9a-zA-Z_]+"
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "mode": "bad"}) == (
        "mode must be one of: best match, prob match"
    )
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "p_thres": 1.5}) == "p_thres must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "min_prop": -0.1}) == "min_prop must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "dotplot_generate": "bad"}) == (
        "dotplot_generate must be one of: no, yes"
    )
    assert node_class.VALIDATE_INPUTS(
        {"adata": "query.h5ad", "dotplot_generate": "yes", "dotplot_reference": "cell-type"}
    ) == "dotplot_reference must match [0-9a-zA-Z_]+"
    assert node_class.VALIDATE_INPUTS(
        {"adata": "query.h5ad", "dotplot_generate": "yes", "dotplot_prediction": "bad"}
    ) == "dotplot_prediction must be one of: majority_voting, predicted_labels"
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "dotplot_generate": "yes", "dotplot_format": "jpg"}) == (
        "dotplot_format must be one of: png, pdf, svg"
    )
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "batch_number": -1}) == (
        "batch_number must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "batch_size": 0}) == (
        "batch_size must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "epochs": 0}) == (
        "epochs must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad", "top_genes": 0}) == (
        "top_genes must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"adata": "query.h5ad"}) is True


def test_celltypist_accepts_batch_number_0_where_no_batches_are_used() -> None:
    node_class = _node_class("celltypist")
    training = {
        "adata": "query.h5ad",
        "model_source": "history",
        "history_model_select": "train_model",
        "train_anndata": "training.h5ad",
        "labels": "cell_type",
        "batch_number": 0,
    }

    assert node_class.VALIDATE_INPUTS(training) is True
    assert node_class.VALIDATE_INPUTS({**training, "mini_batch": False}) is True
    assert node_class.VALIDATE_INPUTS({**training, "model_source": "cached", "mini_batch": True}) is True
    assert node_class.VALIDATE_INPUTS({**training, "mini_batch": True, "batch_number": 1}) is True


def test_modify_loom_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    assert file_extension_for("LOOM") == ".loom"

    node_info = shared_builtin_registry().object_info()["modify_loom"]

    assert node_info["display_name"] == "Loom operations"
    assert node_info["category"] == "single_cell"
    assert node_info["description"] == "Manipulate, export, and import Loom single-cell data files."
    assert node_info["output"] == ["LOOM", "DIRECTORY", "DIRECTORY"]
    assert node_info["output_name"] == ["loomout", "layer_tsvs", "attribute_tsvs"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["anndata", "scanpy", "loompy", "pandas"]
    assert node_info["documentation_url"] == "https://linnarssonlab.org/loompy/"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/linnarsson-lab/loompy"]
    assert "Loompy" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "loompy_to_tsv" in node_info["search_aliases"]
    assert node_info["version"] == "0.11.4+galaxy3"
    assert node_info["input"]["optional"]["operation"][1]["default"] == "manipulate"
    assert node_info["input"]["optional"]["operation"][1]["options"] == ["manipulate", "export", "import"]
    assert node_info["input"]["optional"]["loom"][0] == "LOOM"
    assert node_info["input"]["optional"]["anndata"][0] == "H5AD"
    assert node_info["input"]["optional"]["layers"][1]["multiple"] is True
    assert node_info["input"]["optional"]["other_files"][1]["multiple"] is True


def test_modify_loom_renders_manipulate_and_export_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("modify_loom")
    tools = _galaxy_helper(tmp_path, "modify_loom.py", "loompy_to_tsv.py", "tsv_to_loompy.py")
    modify_loom = shlex.quote(str(tools / "modify_loom.py"))

    assert node_class.render_command(
        {
            "operation": "manipulate",
            "loom": "add test.loom",
            "add_type": "cols",
            "cols": "cols.tsv",
            "modify_loom_script": str(tools / "modify_loom.py"),
            "output": "/work/modify_loom",
        }
    ) == (
        "mkdir -p /work/modify_loom && cd /work/modify_loom && cp 'add test.loom' converted.loom && "
        f"python {modify_loom} -f converted.loom -a cols -c cols.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"operation": "manipulate"}, tmp_path) == [
        tmp_path / "modify_loom" / "converted.loom",
    ]

    assert node_class.render_command(
        {
            "operation": "manipulate",
            "loom": "addtest.loom",
            "add_type": "layers",
            "layers": ["addlayer1.tsv", "add layer 2.tsv"],
            "modify_loom_script": str(tools / "modify_loom.py"),
            "output": "/work/modify_loom",
        }
    ) == (
        "mkdir -p /work/modify_loom && cd /work/modify_loom && cp addtest.loom converted.loom && "
        f"python {modify_loom} -f converted.loom -a layers -l addlayer1.tsv 'add layer 2.tsv'"
    )
    for operation, name in (("manipulate", "modify_loom.py"), ("export", "loompy_to_tsv.py")):
        with pytest.raises(ValueError, match=f"needs the helper script {name}"):
            node_class.render_command({"operation": operation, "loom": "a.loom", "add_type": "layers", "layers": ["l.tsv"], "output": "/work/modify_loom"})

    assert node_class.render_command(
        {
            "operation": "export",
            "loom": "loomtest.loom",
            "loompy_to_tsv_script": str(tools / "loompy_to_tsv.py"),
            "output": "/work/modify_loom",
        }
    ) == (
        "mkdir -p /work/modify_loom && cd /work/modify_loom && mkdir -p output attributes && "
        f"python {shlex.quote(str(tools / 'loompy_to_tsv.py'))} -f loomtest.loom"
    )
    assert node_class.PLAN_OUTPUTS({"operation": "export"}, tmp_path) == [
        tmp_path / "modify_loom" / "output",
        tmp_path / "modify_loom" / "attributes",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "loom is required when operation is manipulate"
    assert node_class.VALIDATE_INPUTS({"operation": "bad"}) == "operation must be one of: manipulate, export, import"
    assert node_class.VALIDATE_INPUTS({"operation": "manipulate", "loom": "cells.loom", "add_type": "rows"}) == (
        "rows is required when add_type is rows"
    )


def test_modify_loom_renders_import_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("modify_loom")
    tools = _galaxy_helper(tmp_path, "tsv_to_loompy.py")

    assert node_class.render_command(
        {
            "operation": "import",
            "file_type": "ad",
            "anndata": "krumsiek11.h5ad",
            "output": "/work/modify_loom",
        }
    ) == _script_in_its_own_folder(
        "mkdir -p /work/modify_loom && cd /work/modify_loom && cat > modify_loom_import.py <<'PY'\n"
        "import anndata as ad\n"
        "adata = ad.read_h5ad('krumsiek11.h5ad')\n"
        "adata.write_loom('converted.loom')\n"
        "PY\n"
        "PYTHONSAFEPATH=1 python modify_loom_import.py"
    )

    assert node_class.render_command(
        {
            "operation": "import",
            "file_type": "tab",
            "mainmatrix": "firstlayer.tsv",
            "other_files": ["secondlayer.tsv", "third layer.tsv"],
            "coldata": "cols.tsv",
            "rowdata": "rows.tsv",
            "tsv_to_loompy_script": str(tools / "tsv_to_loompy.py"),
            "output": "/work/modify_loom",
        }
    ) == (
        "mkdir -p /work/modify_loom && cd /work/modify_loom && "
        f"python {shlex.quote(str(tools / 'tsv_to_loompy.py'))} -c cols.tsv -r rows.tsv -f firstlayer.tsv secondlayer.tsv 'third layer.tsv'"
    )
    assert node_class.PLAN_OUTPUTS({"operation": "import"}, tmp_path) == [
        tmp_path / "modify_loom" / "converted.loom",
    ]

    assert node_class.VALIDATE_INPUTS({"operation": "import"}) == "anndata is required when file_type is ad"
    assert node_class.VALIDATE_INPUTS({"operation": "import", "file_type": "tab", "mainmatrix": "matrix.tsv"}) == (
        "coldata is required when file_type is tab"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "operation": "import",
            "file_type": "tab",
            "mainmatrix": "matrix.tsv",
            "coldata": "cols.tsv",
            "rowdata": "rows.tsv",
        }
    ) is True


def test_baredsc_1d_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["baredsc_1d"]

    assert info["display_name"] == "baredSC 1d"
    assert info["category"] == "single_cell"
    assert info["description"] == "Compute a one-dimensional baredSC expression distribution for a single gene."
    assert info["input"]["required"]["geneColName"][0] == "STRING"
    assert info["input"]["optional"]["filetype"][1]["default"] == "tabular"
    assert info["input"]["optional"]["filetype"][1]["options"] == ["tabular", "anndata"]
    assert info["input"]["optional"]["filter_nb"][1]["options"] == ["0", "1", "2", "3"]
    assert info["input"]["optional"]["xscale"][1]["default"] == "Seurat"
    assert info["input"]["optional"]["xscale"][1]["options"] == ["Seurat", "log"]
    assert info["input"]["optional"]["automatic_restart"][1]["default"] == "yes"
    assert info["input"]["optional"]["image_file_format"][1]["options"] == ["png", "svg", "pdf"]
    assert info["output"] == ["NPZ", "TXT", "DIRECTORY", "TSV", "IMAGE", "DIRECTORY", "TXT"]
    assert info["output_name"] == ["output", "neff", "qc_plots", "pdf", "plot", "other_outputs", "logevidence"]
    assert info["required_executables"] == ["baredSC_1d", "mkdir", "mv", "gunzip"]
    assert info["required_conda_packages"] == ["baredsc", "gzip"]
    assert info["documentation_url"] == "https://baredsc.readthedocs.io/en/latest/index.html"
    assert info["citation_dois"] == ["10.1186/s12859-021-04507-8"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/s12859-021-04507-8"]
    assert "Bayesian Approach" in info["citation_text"]
    assert "single gene" in info["search_aliases"]


def test_baredsc_1d_renders_tabular_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("baredsc_1d")

    assert node_class.render_command(
        {
            "filetype": "tabular",
            "input": "counts table.tsv",
            "geneColName": "Gene A",
            "filter_nb": "2",
            "metadata1ColName": "cluster",
            "metadata1Values": "B,T",
            "metadata2ColName": "batch",
            "metadata2Values": "batch 1",
            "xmin": -15,
            "xmax": -7,
            "xscale": "log",
            "nx": 25,
            "minScalex": 0.2,
            "seed": 13,
            "nnorm": 1,
            "nsampMCMC": 20000,
            "automatic_restart": "no",
            "title": "first gene 1 gauss",
            "removeFirstSamples": 500,
            "nsampInPlot": 12000,
            "image_file_format": "pdf",
            "prettyBins": 200,
            "osampx": 12,
            "osampxpdf": 6,
            "coviscale": 1.5,
            "nis": 900,
            "burn_custom": "yes",
            "nsampBurnMCMC": 4000,
            "T0BurnMCMC": 120,
            "output": "/work/baredsc_1d",
        }
    ) == (
        "baredSC_1d --input 'counts table.tsv' --geneColName 'Gene A' "
        "--metadata1ColName cluster --metadata1Values B,T --metadata2ColName batch "
        "--metadata2Values 'batch 1' --xmin -15 --xmax -7 --xscale log --nx 25 "
        "--minScale 0.2 --seed 13 --nnorm 1 --nsampMCMC 20000 --title 'first gene 1 gauss' "
        "--removeFirstSamples 500 --nsampInPlot 12000 --prettyBins 200 --osampx 12 "
        "--osampxpdf 6 --coviscale 1.5 --nis 900 --nsampBurnMCMC 4000 --T0BurnMCMC 120 "
        "--output output --figure baredSC.pdf --logevidence logevidence.txt && mkdir -p QC output other_outputs && "
        "mv baredSC_convergence.* QC && mv baredSC_p.pdf QC && mv baredSC_corner.* QC && "
        "mv baredSC_neff.txt output && mv baredSC_pdf.txt output && gunzip baredSC_means.txt.gz && "
        "mv baredSC_* other_outputs"
    )
    assert node_class.PLAN_OUTPUTS({"image_file_format": "pdf"}, tmp_path) == [
        tmp_path / "baredsc_1d" / "output.npz",
        tmp_path / "baredsc_1d" / "output" / "baredSC_neff.txt",
        tmp_path / "baredsc_1d" / "QC",
        tmp_path / "baredsc_1d" / "output" / "baredSC_pdf.txt",
        tmp_path / "baredsc_1d" / "baredSC.pdf",
        tmp_path / "baredsc_1d" / "other_outputs",
        tmp_path / "baredsc_1d" / "logevidence.txt",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "geneColName is required"
    assert node_class.VALIDATE_INPUTS({"geneColName": "Gene A"}) == "input is required when filetype is tabular"
    assert node_class.VALIDATE_INPUTS({"geneColName": "Gene A", "filetype": "bad", "input": "counts.tsv"}) == (
        "filetype must be one of: tabular, anndata"
    )
    assert node_class.VALIDATE_INPUTS(
        {"geneColName": "Gene A", "filetype": "anndata", "input": "counts.tsv"}
    ) == "inputAnnData is required when filetype is anndata"
    assert node_class.VALIDATE_INPUTS({"geneColName": "Gene A", "input": "counts.tsv", "filter_nb": "4"}) == (
        "filter_nb must be one of: 0, 1, 2, 3"
    )
    assert node_class.VALIDATE_INPUTS({"geneColName": "Gene A", "input": "counts.tsv", "xscale": "bad"}) == (
        "xscale must be one of: Seurat, log"
    )
    assert node_class.VALIDATE_INPUTS({"geneColName": "Gene A", "input": "counts.tsv", "automatic_restart": "bad"}) == (
        "automatic_restart must be one of: yes, no"
    )
    assert node_class.VALIDATE_INPUTS({"geneColName": "Gene A", "input": "counts.tsv", "image_file_format": "jpg"}) == (
        "image_file_format must be one of: png, svg, pdf"
    )
    assert node_class.VALIDATE_INPUTS({"geneColName": "Gene A", "input": "counts.tsv", "nx": 0}) == (
        "nx must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"geneColName": "Gene A", "input": "counts.tsv", "nnorm": 0}) == (
        "nnorm must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"geneColName": "Gene A", "input": "counts.tsv"}) is True


def test_baredsc_1d_renders_anndata_minimal_seurat_command() -> None:
    node_class = _node_class("baredsc_1d")

    assert node_class.render_command(
        {
            "filetype": "anndata",
            "inputAnnData": "cells.h5ad",
            "geneColName": "GeneB",
            "targetSum": 0,
            "automatic_restart": "yes",
            "minNeff": 400,
            "output": "/work/baredsc_1d",
        }
    ) == (
        "baredSC_1d --inputAnnData cells.h5ad --geneColName GeneB --xmin 0 --xmax 2.5 "
        "--xscale Seurat --targetSum 0 --nx 100 --minScale 0.1 --seed 1 --nnorm 2 "
        "--nsampMCMC 100000 --minNeff 400 --nsampInPlot 100000 --osampx 10 --osampxpdf 5 "
        "--coviscale 1 --nis 1000 --output output --figure baredSC.png --logevidence logevidence.txt && "
        "mkdir -p QC output other_outputs && mv baredSC_convergence.* QC && mv baredSC_p.png QC && "
        "mv baredSC_corner.* QC && mv baredSC_neff.txt output && mv baredSC_pdf.txt output && "
        "gunzip baredSC_means.txt.gz && mv baredSC_* other_outputs"
    )


def test_baredsc_2d_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["baredsc_2d"]

    assert info["display_name"] == "baredSC 2d"
    assert info["category"] == "single_cell"
    assert info["description"] == "Compute a two-dimensional baredSC expression distribution for a pair of genes."
    assert info["input"]["required"]["geneXColName"][0] == "STRING"
    assert info["input"]["required"]["geneYColName"][0] == "STRING"
    assert info["input"]["optional"]["filetype"][1]["options"] == ["tabular", "anndata"]
    assert info["input"]["optional"]["ny"][1]["default"] == 100
    assert info["input"]["optional"]["prettyBinsx"][1]["default"] == -1
    assert info["input"]["optional"]["prettyBinsy"][1]["default"] == -1
    assert info["input"]["optional"]["log1pColorScale"][1]["default"] is False
    assert info["input"]["optional"]["scalePrior"][1]["default"] == 0.3
    assert info["output"] == ["NPZ", "TXT", "DIRECTORY", "TSV", "TSV", "IMAGE", "DIRECTORY", "TXT"]
    assert info["output_name"] == [
        "output",
        "neff",
        "qc_plots",
        "pdf2d",
        "pdf2d_flat",
        "plot",
        "other_outputs",
        "logevidence",
    ]
    assert info["required_executables"] == ["baredSC_2d", "mkdir", "mv"]
    assert info["required_conda_packages"] == ["baredsc", "gzip"]
    assert info["documentation_url"] == "https://baredsc.readthedocs.io/en/latest/index.html"
    assert info["citation_dois"] == ["10.1186/s12859-021-04507-8"]
    assert "Bayesian Approach" in info["citation_text"]
    assert "pair of genes" in info["search_aliases"]


def test_baredsc_2d_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("baredsc_2d")

    assert node_class.render_command(
        {
            "filetype": "tabular",
            "input": "counts.tsv",
            "geneXColName": "Gene X",
            "geneYColName": "Gene Y",
            "filter_nb": "1",
            "metadata1ColName": "cluster",
            "metadata1Values": "1.0",
            "xmin": -12,
            "xmax": -7,
            "nx": 25,
            "minScalex": 0.2,
            "ymin": -11,
            "ymax": -6,
            "ny": 30,
            "minScaley": 0.25,
            "xscale": "log",
            "seed": 3,
            "nnorm": 2,
            "nsampMCMC": 10000,
            "automatic_restart": "yes",
            "minNeff": 300,
            "title": "TEST2",
            "removeFirstSamples": 250,
            "nsampInPlot": 8000,
            "image_file_format": "pdf",
            "prettyBinsx": 50,
            "prettyBinsy": 60,
            "splity": "-10.5 -9.5",
            "log1pColorScale": True,
            "osampx": 12,
            "osampxpdf": 4,
            "osampy": 13,
            "osampypdf": 5,
            "coviscale": 1.2,
            "nis": 700,
            "scalePrior": 0.4,
            "burn_custom": "yes",
            "nsampBurnMCMC": -1,
            "T0BurnMCMC": 110,
            "output": "/work/baredsc_2d",
        }
    ) == (
        "baredSC_2d --input counts.tsv --geneXColName 'Gene X' --geneYColName 'Gene Y' "
        "--metadata1ColName cluster --metadata1Values 1.0 --xmin -12 --xmax -7 --nx 25 "
        "--minScalex 0.2 --ymin -11 --ymax -6 --ny 30 --minScaley 0.25 --scale log --seed 3 "
        "--nnorm 2 --nsampMCMC 10000 --minNeff 300 --title TEST2 --removeFirstSamples 250 "
        "--nsampInPlot 8000 --prettyBinsx 50 --prettyBinsy 60 --splity -10.5 -9.5 "
        "--log1pColorScale --osampx 12 --osampxpdf 4 --osampy 13 --osampypdf 5 --coviscale 1.2 "
        "--nis 700 --scalePrior 0.4 --T0BurnMCMC 110 --output output --figure baredSC.pdf "
        "--logevidence logevidence.txt && mkdir -p QC output other_outputs && mv baredSC_convergence.* QC && "
        "mv baredSC_p.pdf QC && mv baredSC_corner.* QC && mv baredSC_neff.txt output && "
        "mv baredSC_pdf2d.txt output && mv baredSC_pdf2d_flat.txt output && mv baredSC_* other_outputs"
    )
    assert node_class.PLAN_OUTPUTS({"image_file_format": "pdf"}, tmp_path) == [
        tmp_path / "baredsc_2d" / "output.npz",
        tmp_path / "baredsc_2d" / "output" / "baredSC_neff.txt",
        tmp_path / "baredsc_2d" / "QC",
        tmp_path / "baredsc_2d" / "output" / "baredSC_pdf2d.txt",
        tmp_path / "baredsc_2d" / "output" / "baredSC_pdf2d_flat.txt",
        tmp_path / "baredsc_2d" / "baredSC.pdf",
        tmp_path / "baredsc_2d" / "other_outputs",
        tmp_path / "baredsc_2d" / "logevidence.txt",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "geneXColName is required"
    assert node_class.VALIDATE_INPUTS({"geneXColName": "Gene X"}) == "geneYColName is required"
    assert node_class.VALIDATE_INPUTS({"geneXColName": "Gene X", "geneYColName": "Gene Y"}) == (
        "input is required when filetype is tabular"
    )
    assert node_class.VALIDATE_INPUTS(
        {"geneXColName": "Gene X", "geneYColName": "Gene Y", "input": "counts.tsv", "ny": 0}
    ) == "ny must be greater than or equal to 1"
    assert node_class.VALIDATE_INPUTS(
        {"geneXColName": "Gene X", "geneYColName": "Gene Y", "input": "counts.tsv", "xscale": "bad"}
    ) == "xscale must be one of: Seurat, log"
    assert node_class.VALIDATE_INPUTS(
        {"geneXColName": "Gene X", "geneYColName": "Gene Y", "input": "counts.tsv", "splity": "bad"}
    ) == "splity must be space-separated numeric thresholds"
    assert node_class.VALIDATE_INPUTS({"geneXColName": "Gene X", "geneYColName": "Gene Y", "input": "counts.tsv"}) is True


def test_baredsc_2d_renders_anndata_minimal_seurat_command() -> None:
    node_class = _node_class("baredsc_2d")

    assert node_class.render_command(
        {
            "filetype": "anndata",
            "inputAnnData": "cells.h5ad",
            "geneXColName": "GeneX",
            "geneYColName": "GeneY",
            "targetSum": 0,
            "automatic_restart": "no",
            "output": "/work/baredsc_2d",
        }
    ) == (
        "baredSC_2d --inputAnnData cells.h5ad --geneXColName GeneX --geneYColName GeneY "
        "--xmin 0 --xmax 2.5 --nx 100 --minScalex 0.1 --ymin 0 --ymax 2.5 --ny 100 "
        "--minScaley 0.1 --scale Seurat --targetSum 0 --seed 1 --nnorm 2 --nsampMCMC 100000 "
        "--nsampInPlot 100000 --osampx 10 --osampxpdf 4 --osampy 10 --osampypdf 4 "
        "--coviscale 1 --nis 1000 --scalePrior 0.3 --output output --figure baredSC.png "
        "--logevidence logevidence.txt && mkdir -p QC output other_outputs && mv baredSC_convergence.* QC && "
        "mv baredSC_p.png QC && mv baredSC_corner.* QC && mv baredSC_neff.txt output && "
        "mv baredSC_pdf2d.txt output && mv baredSC_pdf2d_flat.txt output && mv baredSC_* other_outputs"
    )


def test_baredsc_combine_1d_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["baredsc_combine_1d"]

    assert info["display_name"] == "Combine multiple 1D Models"
    assert info["category"] == "single_cell"
    assert info["description"] == "Combine multiple one-dimensional baredSC model archives for a single gene."
    assert info["input"]["required"]["outputs"][0] == "FILE"
    assert info["input"]["required"]["outputs"][1]["is_list"] is True
    assert info["input"]["required"]["geneColName"][0] == "STRING"
    assert info["input"]["optional"]["filetype"][1]["options"] == ["tabular", "anndata"]
    assert info["input"]["optional"]["prettyBins"][1]["default"] == -1
    assert info["output"] == ["TSV", "IMAGE", "DIRECTORY"]
    assert info["output_name"] == ["pdf", "plot", "other_outputs"]
    assert info["required_executables"] == ["combineMultipleModels_1d", "ln", "mkdir", "mv", "gunzip"]
    assert info["required_conda_packages"] == ["baredsc", "gzip"]
    assert info["documentation_url"] == "https://baredsc.readthedocs.io/en/latest/index.html"
    assert info["citation_dois"] == ["10.1186/s12859-021-04507-8"]
    assert "Bayesian Approach" in info["citation_text"]
    assert "combine 1D" in info["search_aliases"]


def test_baredsc_combine_1d_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("baredsc_combine_1d")

    assert node_class.render_command(
        {
            "outputs": ["small 1gauss.npz", "small_2gauss.npz"],
            "filetype": "tabular",
            "input": "counts.tsv",
            "geneColName": "Gene A",
            "filter_nb": "1",
            "metadata1ColName": "cluster",
            "metadata1Values": "A,B",
            "xmin": -2,
            "xmax": 3,
            "xscale": "Seurat",
            "targetSum": 0,
            "nx": 10,
            "minScalex": 0.3,
            "seed": 5,
            "title": "combine 1 and 2 gauss",
            "removeFirstSamples": 25,
            "nsampInPlot": 4000,
            "prettyBins": 100,
            "image_file_format": "svg",
            "osampx": 12,
            "osampxpdf": 6,
            "coviscale": 1.5,
            "nis": 900,
            "output": "/work/baredsc_combine_1d",
        }
    ) == (
        "ln -sf 'small 1gauss.npz' 0.npz && ln -sf small_2gauss.npz 1.npz && "
        "combineMultipleModels_1d --input counts.tsv --geneColName 'Gene A' "
        "--metadata1ColName cluster --metadata1Values A,B --outputs 0 1 --xmin -2 --xmax 3 "
        "--xscale Seurat --targetSum 0 --nx 10 --minScale 0.3 --seed 5 "
        "--title 'combine 1 and 2 gauss' --removeFirstSamples 25 --nsampInPlot 4000 "
        "--prettyBins 100 --osampx 12 --osampxpdf 6 --coviscale 1.5 --nis 900 "
        "--figure baredSC.svg && mkdir -p output other_outputs && mv baredSC_pdf.txt output && "
        "gunzip baredSC_means.txt.gz && mv baredSC_* other_outputs"
    )
    assert node_class.PLAN_OUTPUTS({"image_file_format": "svg"}, tmp_path) == [
        tmp_path / "baredsc_combine_1d" / "output" / "baredSC_pdf.txt",
        tmp_path / "baredsc_combine_1d" / "baredSC.svg",
        tmp_path / "baredsc_combine_1d" / "other_outputs",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "outputs is required"
    assert node_class.VALIDATE_INPUTS({"outputs": ["small_1gauss.npz"]}) == "geneColName is required"
    assert node_class.VALIDATE_INPUTS({"outputs": ["small_1gauss.npz"], "geneColName": "Gene A"}) == (
        "input is required when filetype is tabular"
    )
    assert node_class.VALIDATE_INPUTS(
        {"outputs": ["small_1gauss.npz"], "geneColName": "Gene A", "input": "counts.tsv", "prettyBins": -2}
    ) == "prettyBins must be greater than or equal to -1"
    assert (
        node_class.VALIDATE_INPUTS(
            {"outputs": ["small_1gauss.npz"], "geneColName": "Gene A", "input": "counts.tsv"}
        )
        is True
    )


def test_baredsc_combine_2d_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["baredsc_combine_2d"]

    assert info["display_name"] == "Combine multiple 2D Models"
    assert info["category"] == "single_cell"
    assert info["description"] == "Combine multiple two-dimensional baredSC model archives for a pair of genes."
    assert info["input"]["required"]["outputs"][0] == "FILE"
    assert info["input"]["required"]["outputs"][1]["is_list"] is True
    assert info["input"]["required"]["geneXColName"][0] == "STRING"
    assert info["input"]["required"]["geneYColName"][0] == "STRING"
    assert info["input"]["optional"]["getPVal"][1]["default"] is False
    assert info["input"]["optional"]["prettyBinsx"][1]["default"] == -1
    assert info["input"]["optional"]["scalePrior"][1]["default"] == 0.3
    assert info["output"] == ["TSV", "TSV", "IMAGE", "DIRECTORY"]
    assert info["output_name"] == ["pdf2d", "pdf2d_flat", "plot", "other_outputs"]
    assert info["required_executables"] == ["combineMultipleModels_2d", "ln", "mkdir", "mv"]
    assert info["required_conda_packages"] == ["baredsc", "gzip"]
    assert info["documentation_url"] == "https://baredsc.readthedocs.io/en/latest/index.html"
    assert info["citation_dois"] == ["10.1186/s12859-021-04507-8"]
    assert "Bayesian Approach" in info["citation_text"]
    assert "combine 2D" in info["search_aliases"]


def test_baredsc_combine_2d_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("baredsc_combine_2d")

    assert node_class.render_command(
        {
            "outputs": ["2d small 1gauss.npz", "2d_small_2gauss.npz"],
            "filetype": "tabular",
            "input": "counts.tsv",
            "geneXColName": "Gene X",
            "geneYColName": "Gene Y",
            "filter_nb": "1",
            "metadata1ColName": "cluster",
            "metadata1Values": "A,B",
            "xmin": -2,
            "xmax": 3,
            "nx": 10,
            "minScalex": 0.3,
            "ymin": -1,
            "ymax": 4,
            "ny": 12,
            "minScaley": 0.4,
            "xscale": "Seurat",
            "targetSum": 0,
            "seed": 5,
            "title": "combine 2d models",
            "removeFirstSamples": 25,
            "nsampInPlot": 4000,
            "prettyBinsx": 20,
            "prettyBinsy": 30,
            "splity": "1 2",
            "log1pColorScale": True,
            "image_file_format": "pdf",
            "getPVal": True,
            "osampx": 12,
            "osampxpdf": 4,
            "osampy": 13,
            "osampypdf": 5,
            "coviscale": 1.5,
            "nis": 900,
            "scalePrior": 0.4,
            "output": "/work/baredsc_combine_2d",
        }
    ) == (
        "ln -sf '2d small 1gauss.npz' 0.npz && ln -sf 2d_small_2gauss.npz 1.npz && "
        "combineMultipleModels_2d --input counts.tsv --geneXColName 'Gene X' --geneYColName 'Gene Y' "
        "--metadata1ColName cluster --metadata1Values A,B --outputs 0 1 --xmin -2 --xmax 3 --nx 10 "
        "--minScalex 0.3 --ymin -1 --ymax 4 --ny 12 --minScaley 0.4 --scale Seurat --targetSum 0 "
        "--seed 5 --title 'combine 2d models' --removeFirstSamples 25 --nsampInPlot 4000 "
        "--prettyBinsx 20 --prettyBinsy 30 --splity 1 2 --log1pColorScale --osampx 12 "
        "--osampxpdf 4 --osampy 13 --osampypdf 5 --coviscale 1.5 --nis 900 --scalePrior 0.4 "
        "--getPVal --figure baredSC.pdf && mkdir -p output other_outputs && mv baredSC_pdf2d.txt output && "
        "mv baredSC_pdf2d_flat.txt output && mv baredSC_* other_outputs"
    )
    assert node_class.PLAN_OUTPUTS({"image_file_format": "pdf"}, tmp_path) == [
        tmp_path / "baredsc_combine_2d" / "output" / "baredSC_pdf2d.txt",
        tmp_path / "baredsc_combine_2d" / "output" / "baredSC_pdf2d_flat.txt",
        tmp_path / "baredsc_combine_2d" / "baredSC.pdf",
        tmp_path / "baredsc_combine_2d" / "other_outputs",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "outputs is required"
    assert node_class.VALIDATE_INPUTS({"outputs": ["2d_small_1gauss.npz"]}) == "geneXColName is required"
    assert node_class.VALIDATE_INPUTS({"outputs": ["2d_small_1gauss.npz"], "geneXColName": "Gene X"}) == (
        "geneYColName is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "outputs": ["2d_small_1gauss.npz"],
            "geneXColName": "Gene X",
            "geneYColName": "Gene Y",
            "input": "counts.tsv",
            "prettyBinsx": -2,
        }
    ) == "prettyBinsx must be greater than or equal to -1"
    assert (
        node_class.VALIDATE_INPUTS(
            {"outputs": ["2d_small_1gauss.npz"], "geneXColName": "Gene X", "geneYColName": "Gene Y", "input": "counts.tsv"}
        )
        is True
    )


class _ShellContext:
    """A run's context that starts each command in the shell, in the folder the node asks for."""

    def __init__(self, node_dir: Path, bin_folder: Path) -> None:
        self.node_dir = node_dir
        self.bin_folder = bin_folder

    async def run_command(self, command: str, *, cwd: str, **_kwargs: Any) -> dict[str, Any]:
        ran = _in_a_shell(command, Path(cwd), self.bin_folder)
        return {"returncode": ran.returncode, "stdout": ran.stdout, "stderr": ran.stderr}


# What each tool writes beside its figure baredSC.png (oned.py, twod.py and common.py of baredSC 1.1.3).
_QC_FILES = ["baredSC_convergence.png", "baredSC_neff.txt", "baredSC_p.png", "baredSC_p.txt", "baredSC_corner.png"]
_FILES_1D = ["baredSC_with_posterior.png", "baredSC_pdf.txt", "baredSC_individuals.png", "baredSC_means.txt.gz"]
_FILES_2D = ["baredSC_median.png", "baredSC_individuals.png", "baredSC_corr.txt", "baredSC_pdf2d.txt",
             "baredSC_pdf2d_flat.txt", "baredSC_split1.0.png", "baredSC_split1.0_renorm.png", "baredSC_split1.0.txt"]
_OTHER_1D = {"baredSC_with_posterior.png", "baredSC_individuals.png", "baredSC_means.txt"}
_OTHER_2D = set(_FILES_2D) - {"baredSC_pdf2d.txt", "baredSC_pdf2d_flat.txt"}


@pytest.mark.asyncio
@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize(
    ("node_id", "program", "written", "other"),
    [
        ("baredsc_1d", "baredSC_1d", [*_QC_FILES, *_FILES_1D, "output.npz", "logevidence.txt"],
         {*_OTHER_1D, "baredSC_p.txt"}),
        ("baredsc_2d", "baredSC_2d", [*_QC_FILES, *_FILES_2D, "output.npz", "logevidence.txt"],
         {*_OTHER_2D, "baredSC_p.txt"}),
        ("baredsc_combine_1d", "combineMultipleModels_1d", _FILES_1D, _OTHER_1D),
        ("baredsc_combine_2d", "combineMultipleModels_2d", _FILES_2D, _OTHER_2D),
    ],
)
async def test_baredsc_run_gives_out_every_file_the_tool_writes(
    tmp_path: Path, node_id: str, program: str, written: list[str], other: set[str],
) -> None:
    ready = tmp_path / "ready"
    ready.mkdir()
    for name in ["baredSC.png", *written]:
        (ready / name).write_bytes(gzip.compress(b"1\n") if name.endswith(".gz") else b"x")
    counts, model = tmp_path / "counts.tsv", tmp_path / "model.npz"
    counts.write_text("x", encoding="utf-8")
    model.write_text("x", encoding="utf-8")
    step = tmp_path / "step"
    step.mkdir()
    context = _ShellContext(step, _stand_in_bin(tmp_path, {program: f"cp {shlex.quote(ready.as_posix())}/* .\n"}))
    inputs = {"input": counts.as_posix(), "geneColName": "A"}
    if node_id.endswith("2d"):
        inputs = {"input": counts.as_posix(), "geneXColName": "A", "geneYColName": "B", "splity": "1"}
    if "combine" in node_id:
        inputs["outputs"] = [model.as_posix()]
    node_class = _node_class(node_id)

    result = await node_class().run(context=context, **inputs)

    assert [Path(path) for path in result] == node_class._output_paths({}, step)
    assert all(Path(path).exists() for path in result)
    assert {path.name for path in (step / node_id / "other_outputs").iterdir()} == other


@pytest.mark.parametrize("node_id", ["baredsc_combine_1d", "baredsc_combine_2d"])
def test_baredsc_combine_says_which_inputs_have_no_effect(node_id: str) -> None:
    node_class = _node_class(node_id)
    optional = node_class.INPUT_TYPES()["optional"]
    unused = [name for name, (_kind, options) in optional.items() if "no effect" in options.get("description", "")]
    assert unused == [
        "nnorm", "nsampMCMC", "automatic_restart", "minNeff", "burn_custom", "nsampBurnMCMC", "T0BurnMCMC",
    ]
    gene = {"geneColName": "A"} if node_id.endswith("1d") else {"geneXColName": "A", "geneYColName": "B"}
    given = {"outputs": ["m.npz"], "input": "c.tsv", **gene, "output": "/work/x"}
    changed = {"nnorm": 3, "nsampMCMC": 5, "automatic_restart": "no", "minNeff": 7, "burn_custom": "yes",
               "nsampBurnMCMC": 9, "T0BurnMCMC": 11}
    assert node_class.render_command({**given, **changed}) == node_class.render_command(given)


def test_cite_seq_count_names_the_unmapped_tags_with_and_without_the_dense_table(tmp_path: Path) -> None:
    node_class = _node_class("cite_seq_count")
    for dense in (False, True):
        mapped = node_class.MAP_PLANNED_OUTPUTS(
            node_class.PLAN_OUTPUTS({"dense": dense, "unknown_tags_output": True}, tmp_path)
        )
        assert mapped["unmapped_tags"] == tmp_path / "cite_seq_count" / "unmapped.csv"
        assert ("dense_output_matrix" in mapped) is dense
    mapped = node_class.MAP_PLANNED_OUTPUTS(node_class.PLAN_OUTPUTS({"dense": True}, tmp_path))
    assert tuple(mapped) == node_class.RETURN_NAMES[:-1]


def test_cite_seq_count_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["cite_seq_count"]

    assert node_info["display_name"] == "CITE-seq-Count"
    assert node_info["category"] == "single_cell"
    assert node_info["description"] == (
        "Count CMO/HTO tags from raw CITE-seq or cell-hashing FASTQ reads. "
        "The outputs named 'filtered' count UMIs and the others count reads, for the same cells."
    )
    assert node_info["input"]["required"]["input_type"][0] == "STRING"
    assert node_info["input"]["required"]["input_type"][1]["default"] == "repeat"
    assert node_info["input"]["required"]["input_type"][1]["options"] == ["repeat", "list_paired"]
    assert node_info["input"]["required"]["tags"][0] == "CSV"
    assert node_info["input"]["optional"]["input1"][0] == "FASTQ"
    assert node_info["input"]["optional"]["input1"][1]["is_list"] is True
    assert node_info["input"]["optional"]["input2"][0] == "FASTQ"
    assert node_info["input"]["optional"]["input_collection"][0] == "JSON"
    assert node_info["input"]["optional"]["chemistry"][1]["default"] == "v2"
    assert node_info["input"]["optional"]["chemistry"][1]["options"] == ["v2", "v3", "custom"]
    assert node_info["input"]["optional"]["cell_barcode_first_base"][1]["default"] == 1
    assert node_info["input"]["optional"]["cell_barcode_last_base"][1]["default"] == 16
    assert node_info["input"]["optional"]["umi_first_base"][1]["default"] == 17
    assert node_info["input"]["optional"]["umi_last_base"][1]["default"] == 26
    assert node_info["input"]["optional"]["bc_collapsing_dist"][1]["default"] == 1
    assert node_info["input"]["optional"]["bc_collapsing_dist"][1]["min"] == 0
    assert node_info["input"]["optional"]["umi_collapsing_dist"][1]["default"] == 2
    assert node_info["input"]["optional"]["no_umi_correction"][1]["default"] is False
    assert node_info["input"]["optional"]["expected_cells"][1]["default"] == 3000
    assert node_info["input"]["optional"]["expected_cells"][1]["min"] == 1
    assert node_info["input"]["optional"]["whitelist"][0] == "FILE"
    assert node_info["input"]["optional"]["max_error"][1]["default"] == 2
    assert node_info["input"]["optional"]["start_trim"][1]["default"] == 0
    assert node_info["input"]["optional"]["sliding_window"][1]["default"] is False
    assert node_info["input"]["optional"]["dense"][1]["default"] is False
    assert node_info["input"]["optional"]["first_n"][1]["default"] == 0
    assert node_info["input"]["optional"]["unknown_tags_output"][1]["default"] is False
    assert node_info["input"]["optional"]["unknown_top_tags"][1]["default"] == 100
    assert node_info["input"]["optional"]["threads"][1]["default"] == 4
    assert node_info["output"] == ["YAML", "TSV", "TSV", "FILE", "TSV", "TSV", "FILE", "TSV", "CSV"]
    assert node_info["output_name"] == [
        "report",
        "output_features",
        "output_barcodes",
        "output_matrix",
        "output_features_filtered",
        "output_barcodes_filtered",
        "output_matrix_filtered",
        "dense_output_matrix",
        "unmapped_tags",
    ]
    assert node_info["required_executables"] == ["CITE-seq-Count", "gunzip"]
    assert node_info["required_conda_packages"] == [
        "cite-seq-count",
        "python",
        "umi_tools",
        "python-levenshtein",
        "levenshtein",
        "pandas",
        "bzip2",
        "expat",
        "multiprocess",
        "numpy",
        "pysam",
        "scipy",
    ]
    assert node_info["documentation_url"] == "https://hoohm.github.io/CITE-seq-Count/"
    assert node_info["citation_dois"] == ["10.5281/zenodo.2585469"]
    assert node_info["citation_urls"] == ["https://doi.org/10.5281/zenodo.2585469"]
    assert "UMI and read counts" in node_info["citation_text"]
    assert "cell hashing" in node_info["search_aliases"]
    assert "HTO" in node_info["search_aliases"]
    assert node_info["version"] == "1.4.4+galaxy0"


def test_cite_seq_count_renders_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cite_seq_count")

    assert node_class.render_command(
        {
            "input_type": "repeat",
            "input1": ["barcode R1.fastq.gz", "barcode R1 second.fastq.gz"],
            "input2": ["hto R2.fastq.gz", "hto R2 second.fastq.gz"],
            "tags": "tags.csv",
            "chemistry": "v3",
            "no_umi_correction": True,
            "expected_cells": 5000,
            "whitelist": "cell whitelist.tsv",
            "max_error": 3,
            "start_trim": 2,
            "sliding_window": True,
            "dense": True,
            "first_n": 1000,
            "unknown_tags_output": True,
            "unknown_top_tags": 25,
            "threads": 8,
            "output": "/work/cite_seq_count",
        }
    ) == (
        "mkdir -p /work/cite_seq_count && cd /work/cite_seq_count && CITE-seq-Count "
        "--threads ${GALAXY_SLOTS:-8} --read1 'barcode R1.fastq.gz,barcode R1 second.fastq.gz' "
        "--read2 'hto R2.fastq.gz,hto R2 second.fastq.gz' --tags tags.csv "
        "--cell_barcode_first_base 1 --cell_barcode_last_base 16 --umi_first_base 17 --umi_last_base 28 "
        "--bc_collapsing_dist 1 --umi_collapsing_dist 2 --no_umi_correction --expected_cells 5000 "
        "--whitelist 'cell whitelist.tsv' --max-error 3 --start-trim 2 --sliding-window --dense "
        "--first_n 1000 --unknown-top-tags 25 && gunzip Results/read_count/barcodes.tsv.gz && "
        "gunzip Results/read_count/features.tsv.gz && gunzip Results/read_count/matrix.mtx.gz && "
        "gunzip Results/umi_count/barcodes.tsv.gz && gunzip Results/umi_count/features.tsv.gz && "
        "gunzip Results/umi_count/matrix.mtx.gz && mv Results/run_report.yaml run_report.yaml && "
        "mv Results/read_count/features.tsv read_count_features.tsv && "
        "mv Results/read_count/barcodes.tsv read_count_barcodes.tsv && "
        "mv Results/read_count/matrix.mtx read_count_matrix.mtx && "
        "mv Results/umi_count/features.tsv umi_count_features.tsv && "
        "mv Results/umi_count/barcodes.tsv umi_count_barcodes.tsv && "
        "mv Results/umi_count/matrix.mtx umi_count_matrix.mtx && mv Results/dense_umis.tsv dense_umis.tsv && "
        "mv Results/unmapped.csv unmapped.csv"
    )
    assert node_class.render_command(
        {
            "input_type": "list_paired",
            "input_collection": {"forward": "R1.fastq.gz", "reverse": "R2.fastq.gz"},
            "tags": "tags.csv",
            "output": "/work/cite_seq_count",
        }
    ) == (
        "mkdir -p /work/cite_seq_count && cd /work/cite_seq_count && CITE-seq-Count "
        "--threads ${GALAXY_SLOTS:-4} --read1 R1.fastq.gz --read2 R2.fastq.gz --tags tags.csv "
        "--cell_barcode_first_base 1 --cell_barcode_last_base 16 --umi_first_base 17 --umi_last_base 26 "
        "--bc_collapsing_dist 1 --umi_collapsing_dist 2 --expected_cells 3000 --max-error 2 && "
        "gunzip Results/read_count/barcodes.tsv.gz && gunzip Results/read_count/features.tsv.gz && "
        "gunzip Results/read_count/matrix.mtx.gz && gunzip Results/umi_count/barcodes.tsv.gz && "
        "gunzip Results/umi_count/features.tsv.gz && gunzip Results/umi_count/matrix.mtx.gz && "
        "mv Results/run_report.yaml run_report.yaml && mv Results/read_count/features.tsv read_count_features.tsv && "
        "mv Results/read_count/barcodes.tsv read_count_barcodes.tsv && "
        "mv Results/read_count/matrix.mtx read_count_matrix.mtx && "
        "mv Results/umi_count/features.tsv umi_count_features.tsv && "
        "mv Results/umi_count/barcodes.tsv umi_count_barcodes.tsv && "
        "mv Results/umi_count/matrix.mtx umi_count_matrix.mtx"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cite_seq_count" / "run_report.yaml",
        tmp_path / "cite_seq_count" / "read_count_features.tsv",
        tmp_path / "cite_seq_count" / "read_count_barcodes.tsv",
        tmp_path / "cite_seq_count" / "read_count_matrix.mtx",
        tmp_path / "cite_seq_count" / "umi_count_features.tsv",
        tmp_path / "cite_seq_count" / "umi_count_barcodes.tsv",
        tmp_path / "cite_seq_count" / "umi_count_matrix.mtx",
    ]
    assert node_class.PLAN_OUTPUTS({"dense": True}, tmp_path) == [
        tmp_path / "cite_seq_count" / "run_report.yaml",
        tmp_path / "cite_seq_count" / "read_count_features.tsv",
        tmp_path / "cite_seq_count" / "read_count_barcodes.tsv",
        tmp_path / "cite_seq_count" / "read_count_matrix.mtx",
        tmp_path / "cite_seq_count" / "umi_count_features.tsv",
        tmp_path / "cite_seq_count" / "umi_count_barcodes.tsv",
        tmp_path / "cite_seq_count" / "umi_count_matrix.mtx",
        tmp_path / "cite_seq_count" / "dense_umis.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "tags is required"
    assert node_class.VALIDATE_INPUTS({"tags": "tags.csv", "input_type": "bad"}) == (
        "input_type must be one of: repeat, list_paired"
    )
    assert node_class.VALIDATE_INPUTS({"tags": "tags.csv", "input_type": "repeat"}) == (
        "input1 and input2 are required for repeat input"
    )
    assert node_class.VALIDATE_INPUTS(
        {"tags": "tags.csv", "input_type": "repeat", "input1": ["R1a", "R1b"], "input2": ["R2a"]}
    ) == "input1 and input2 must contain the same number of FASTQ files"
    assert node_class.VALIDATE_INPUTS(
        {"tags": "tags.csv", "input_type": "repeat", "input1": "R1a,R1b", "input2": "R2a"}
    ) == "input1 and input2 must contain the same number of FASTQ files"
    assert node_class.VALIDATE_INPUTS({"tags": "tags.csv", "input_type": "list_paired", "input_collection": {}}) == (
        "input_collection with forward and reverse reads is required for list_paired input"
    )
    assert node_class.VALIDATE_INPUTS(
        {"tags": "tags.csv", "input_type": "repeat", "input1": ["R1"], "input2": ["R2"], "chemistry": "v4"}
    ) == "chemistry must be one of: v2, v3, custom"
    assert node_class.VALIDATE_INPUTS(
        {
            "tags": "tags.csv",
            "input_type": "repeat",
            "input1": ["R1"],
            "input2": ["R2"],
            "chemistry": "custom",
            "cell_barcode_first_base": 0,
        }
    ) == "cell_barcode_first_base must be greater than or equal to 1"
    assert node_class.VALIDATE_INPUTS(
        {"tags": "tags.csv", "input_type": "repeat", "input1": ["R1"], "input2": ["R2"], "expected_cells": 0}
    ) == "expected_cells must be greater than or equal to 1"
    assert node_class.VALIDATE_INPUTS(
        {"tags": "tags.csv", "input_type": "repeat", "input1": ["R1"], "input2": ["R2"], "max_error": -1}
    ) == "max_error must be greater than or equal to 0"
    assert node_class.VALIDATE_INPUTS(
        {"tags": "tags.csv", "input_type": "repeat", "input1": ["R1"], "input2": ["R2"], "threads": 0}
    ) == "threads must be greater than or equal to 1"
    assert (
        node_class.VALIDATE_INPUTS(
            {
                "tags": "tags.csv",
                "input_type": "repeat",
                "input1": "R1.fastq.gz",
                "input2": "R2.fastq.gz",
                "unknown_tags_output": False,
                "unknown_top_tags": 0,
            }
        )
        is True
    )
    assert (
        node_class.VALIDATE_INPUTS(
            {
                "tags": "tags.csv",
                "input_type": "list_paired",
                "input_collection": {"forward": "R1.fastq.gz", "reverse": "R2.fastq.gz"},
                "chemistry": "custom",
                "cell_barcode_first_base": 1,
                "cell_barcode_last_base": 16,
                "umi_first_base": 17,
                "umi_last_base": 28,
            }
        )
        is True
    )
