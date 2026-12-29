# Stored results

A step that ran once need not run again while nothing it depends on has changed.
Its result is stored under a key; the next run looks the key up. This page says
what the key is made of, what a stored result must still hold, and how cloud runs
share genome indexes.

| Module | What it does |
| --- | --- |
| `bionodulo/execution/cache.py` | `CacheStore`: keys, fingerprints of files and folders, the note of a result's files |
| `bionodulo/execution/engine/env_prefix.py` | `result_cache_key`: the key under which a result is stored |
| `bionodulo/execution/engine/node_policy.py` | `node_cache_key`, `cache_version` |
| `bionodulo/execution/engine/inputs.py` | `values_read_for_key`: which files a step will open |
| `bionodulo/core/files_read.py` | Files that no input is the path of |
| `bionodulo/execution/engine/made_from.py` | What a step hands on to the keys behind it |
| `bionodulo/nodes/packed_files.py` | Whether a packed file is whole |
| `bionodulo/nodes/stored_answers.py` | Whether a download or an answer of a server that is kept still counts |
| `bionodulo/execution/reference_cache.py` | The shared store of genome indexes |

**A result is stored and looked up under `result_cache_key`, through
`cache.find`.** Never use `node_cache_key` alone. Run and dry run ask the same
functions.

## What a key is made of

The key covers the type of the step and its revision, its parameters, the keys of
the steps it reads from, and the content of its input files and folders. It never
holds where a file is or when it was written, so a cloud run that downloads its
inputs again keeps its keys.

- **A file** is hashed whole up to 64 MiB (`WHOLE_FILE_LIMIT`), and up to 1 GiB for
  all files of one step (`WHOLE_FILES_LIMIT`). A text file that can be edited in the
  app (`bionodulo/core/editable_files.py`, up to 5 MiB) is hashed whole beyond that too.
  Any other is known by its size and a hash of its first, middle and last MiB. Every
  step that reads a file pays for this on every run, a stored one too: 64 MiB take
  0.08 s on a fast disk and 0.5 s over a network. `content_hashing: strong` hashes everything, `off` looks at the
  path only.
- **A folder** is known by a sorted list of names and sizes: the first 20,000
  files are listed and the number of files is counted, up to 200,000 entries. The
  first 1,000 files are sampled too, within 32 MiB of reads. `strong` hashes every
  listed file. An empty sub-folder has no effect, because a checkpoint in object
  storage cannot hold one. A link to a folder is walked, unless it leads back to a
  folder it lies in.
- **A file in a folder that was edited in the app** is hashed whole, whatever its
  place in the list, where the samples do not tell all of it. The route that saves an
  edit notes the place and the new content in the store of results
  (`CacheStore.note_edited`), so the edit counts after a restart too, and wherever the
  file or its folder is moved or copied. Emptying the store keeps the notes. A folder
  without an edited file keeps the key it had.
- **What a run adds at its end is left out:** the workflow inside a PNG
  (`embedded_workflow_span`), and `<name>.bionodulo.json` beside `<name>`. So the
  next run still finds a step that read the picture.
- **A folder the step writes to** is known by its path. The name of the input
  decides (`tmp_dir`, `out_dir`, `cache_dir` and others); a class corrects that with
  `WRITTEN_DIRECTORY_INPUTS` or `READ_DIRECTORY_INPUTS`.
- **`threads`** holds the value for the whole machine. A result of a step with
  this input therefore belongs to a machine with that many cores.
- **The class's own word.** `CACHE_VERSION` is raised when a step gives another
  result than before; it must stand in the class that the registry serves. A text
  from `IS_CHANGED` goes into the key, and `None` adds nothing.

## Which files count

The files are those the step will open, found by the same `resolve_file_paths` that
the run uses: a relative path from the workspace first, then from the folder where
the app was started. So `uploads/t.csv` and its full path give one key. `~/x` is read
below the home folder. When a file input holds a relative path that leads nowhere,
the step gets no key: it runs, and what it says about the missing file is never
replaced by an older result.

Every input whose type names a place is a file input (`file_parameter_names`), a
union with such a member included. `ANY` is none. A name without a folder in front
stays as it is, because many tools know such names themselves (`BLOSUM62`). For any
other file it reads, a class says so:

| Name on the class | Meaning |
| --- | --- |
| `FILES_IN_TEXT` | A path inside a longer text, with the shape of the text: `table.tsv:column`, a list, JSON, a command line |
| `FILES_BESIDE` | Files next to an input: an index, the files of a database |
| `OTHER_FILES_READ` | The rest, such as the files a sample sheet names |

A relative path in a longer text is looked for in the workspace too and written in
full into the text the step gets, except in a command line or a script. A tool that
makes a missing index itself has no entry for it, because its step would run once
more after it did.

## Where the tool comes from

A step that needs packages is also keyed by where its tool came from. In the
workflow's environment, and always under isolation `always`, the key holds the
step's own packages, their pins and the named environment
(`node_environment_identity`), but not the id of the environment. So one more tool
in the workflow leaves the finished steps alone. Custom steps in one environment
share the versions that any of them names, so the key of a custom step holds the
pins of the workflow's plan.

A result made with a tool from the system PATH has a key without all that, so it
is not used once the tools are installed. The other way round, a result of the
environment is used under `auto` while the environment is not installed, which is
the state after every added tool. Steps that ask a language model through
`litellm` are left out, since asking again may cost money, and so are declarative
CWL steps, which bring their own runtime.

## What a step hands on

Samples do not show every change of a large file, so a key also holds the keys of
the steps before it. A step whose own result is not stored hands on a key as well:

| The step | hands on |
| --- | --- |
| ran or was taken from the store | its key |
| was run again on request | its key, or what a row below says, and which making of it this is |
| is a subgraph | for each output port the key of the inner step behind it; for its folder a digest of all inner keys |
| is a loop or a Try/Catch | a digest of its inputs and of every step of every pass, or of the last try and the catch |
| stands in a body, or always runs (a CWL step, a Sub-Workflow) | what it was made from: type, version, settings, files from outside the run, the keys of its links |
| is bypassed, or hands an input on unchanged (`PASSES_ON`) | the key of what came in |
| is restored from a checkpoint | what the Checkpoint handed on when it saved the value |
| always runs and has no link in, such as an input step | nothing: it is known by the content of what it hands on; once it was run again on request, its settings and which making it is |
| has no key because a file input leads nowhere, or its `IS_CHANGED` fails or gives NaN | what it was made from; after NaN another key in every run |

- What comes into a subgraph through a port brings its key along. Something without
  a key adds nothing to the key of its reader.
- Each pass of a loop has a key of its own: the place of its items in the list, or
  what the passes before were made from. The settings of the loop are not in it, so a
  subgraph in the body keeps its results when the number of rounds grows. Items typed
  into the loop are known by their content.
- What comes into a Sub-Workflow through a link to `inputs` is written into the text
  of its workflow, where `{{name}}` stands. Only the steps whose text was filled in
  take the key of that link into their own (`FilledIn`).
- A key that says only part of a value does not stand for it (`says_it_all`): that of
  an input step that was run again, that of a text a Sub-Workflow has filled in, and
  one for several links of which not every one has a key. The reader then counts the
  content as well.

**Run again means run again.** When a person forces a step or switches the cache off
for a run, the key is worked out but not looked up. The new result replaces the older
one, and the steps behind it get another key from then on (`CacheStore.made_again`,
`key_for_readers`), so nothing made from the older result comes back. A step without a
stored result notes the new making under the key it hands on. This holds at every
level: a forced loop, subgraph or Sub-Workflow runs everything in it again. The steps
of a forced body note their own making only when the body holds a subgraph or a
Sub-Workflow; in any other body the loop does it for all. When a step fails, its older
result is gone; when the run is stopped, it stays. The store of a Cache Control step
has its own switch (`force_refresh`) and is not touched.

**It reaches what is kept beside the store.** For each step the engine says whether it
was asked for anew (`asking_for`), and whoever keeps an answer asks `may_use`:

- a download in `.bionodulo/url_cache` is fetched again, once for each address in a
  run, also when several steps or passes want it. The older one is replaced only after
  the new one came whole;
- an answer that `APIHttpClient` keeps for some minutes is asked for again;
- a checkpoint from before is not used by the app
  ([whether one still fits](queue-and-history.md#retry-and-going-on-from-a-checkpoint)).

**Clearing the store** (`CacheStore.clear`) counts for the same three. The store gets a
new name each time (`last_cleared`), and a download, an answer and a checkpoint note the
one they were made under. For a checkpoint that is the name from when its run began: the
values in it can be older than a clearing that came while the run was working.

**Steps that ask a server.** HTTP Request and S3 Upload always run, so a request that
changes something is sent in every run. Within `cache_ttl` HTTP Request takes the answer
to the same GET or HEAD from memory. S3 Download puts the ETag of the object into its key
(`IS_CHANGED`), also in a dry run. All others keep their answer
([limits](limits.md#stored-results)).

## What a stored result must hold

A result is handed on only while its files are what the step left. A person can
delete half of an output folder, and a cloud machine can go away while it saves. So
each result has a note of its files (`files_of_result`): size, time and, for files up
to 64 MiB, a hash, for up to 1,000 files and 256 MiB of content. A link is noted with
where it leads. Only what lies in the folder of a step is noted; an output that is
some other path counts while it exists.

`why_not_whole` compares the note with the disk at each look-up, in a dry run too. A
file that is gone, that differs, or that was added to an output folder makes the step
run again, and its log names the file. The same size and time is taken for the same
file. When only the time differs, the noted content decides, and a file without one
counts as changed. On a cloud worker the noted content is read in any case.

Not counted are the workflow that a run adds, empty sub-folders, and what looking at a
folder leaves there (`.DS_Store`, `Thumbs.db`, `desktop.ini`, `._*`, lock files of
Office and LibreOffice). A result without a note is accepted while its paths exist, and
is noted when it is used. One that is not whole stays in the store until the step has
made a new one, because its files may be on a disk that is not mounted.

**A tool must not write into the output folder of the step before it,** an index for
example. That changes the stored result of that step, which runs once more in the next
run if the step that writes the index is taken from the store then. If that step runs
as well, it writes the index again, and the step before runs again each time.

The note costs little: 0.6 s for 20,000 small files on Windows, and 0.13 s to compare
them. Files are read in a worker thread.

## Packed files that break off

bwa, minimap2, kallisto, hisat2, seqtk and others take the place where an interrupted
download breaks off for its end and leave with exit code 0. So
`check_files_brought_in` in `bionodulo/execution/engine/node_runner.py` has every
packed file from outside the run read to its end before a step runs, in the body of a
loop or Try/Catch too (`bionodulo/nodes/packed_files.py`), and the input steps do the same with what they
download. It is asked before a stored result is handed on as well, and before a run
goes on from a checkpoint: a result made from a broken file before this was checked
does not come back. The key of the step does not move, so a result of a whole file
does. A dry run reads no file to its end.

- **Which files.** Those the key of the step holds, and the packed files in a folder it
  is given, found there by their names. Left out is a file in the folder of a step that
  came through a link: a finished step made it. A path that a person typed, into the
  step or into the loop around it, counts wherever it leads, because the run it lies in may have been stopped while the file was
  written. Left out too are the inputs in `FILES_ONLY_NAMED`: Wait For may wait until a
  transfer has ended, and never opens the file.
- **Once.** gzip takes about 20 seconds for a packed gigabyte. What was found is kept by
  path, size, times and inode, in memory and in the store of results. Steps that need a
  file at the same time wait for one reading, and the files of one step are read side by
  side, on as many cores as the step has threads.
- **bgzip** ends a file with an empty block. One that ends so is not read. One without it
  that is whole otherwise gets a warning in the log of the step: it may have broken off
  between two blocks, but some instruments write whole files that way.

## Downloads that break off

`urllib` ends without an error when a connection does. So everything in the app that
fetches a file with it reads the answer through `pieces` in
`bionodulo/core/downloads.py`, which compares what came with the length the server
announced. httpx, botocore and curl compare by themselves.

- **Input steps** and example data fetch the file once more, then the step fails with
  both sizes. A part never gets into the download cache (`.bionodulo/url_cache`).
- **S3 Download** without the AWS CLI goes on where the connection ended.
- **Encoded answers** are compared too: `urllib` unpacks nothing, so the length counts
  exactly what arrives. Many servers name an encoding for each `.gz` file.
- **More than announced** is taken. Over HTTP nothing behind the announced end is read,
  and an FTP server names the size in a remark only.
- **Older entries.** Versions before this check did not compare. A record without
  `length_compared` is one of theirs: the server is asked for the length once, and a
  shorter file is fetched again. Without a connection the file is used, with a warning
  in the log of the step.

## Indexes shared between cloud runs

With `REFERENCE_CACHE_BUCKET` set, seven steps look in a bucket for a finished index
before they build one, and store what they built. All users share the bucket, and
nobody looks at an index again before reads are aligned against it. So its id must say
exactly what it was made from: `compute_ref_id` takes every byte of every file, the
version the program itself gives, and each setting that changes the index.

| Step | Files | Settings in the id |
| --- | --- | --- |
| `star_index` | `reference`, `gtf` | `genome_sa_index_nbases`, `sjdb_overhang` |
| `hisat2_build`, `bowtie2_build` | `reference` | none |
| `bwa_index` | `reference` | `algorithm` |
| `salmon_index`, `kallisto_index` | every file of `transcripts` | `kmer` |
| `cellranger_mkref` | `fasta`, `gtf` and their names, which the reference records | `genome_name`, `ref_version`, `memory` (it decides how much of the suffix array STAR leaves out) |

`threads` is in none of them: it says how the work is divided, not what is made.
Without an answer to the question for the version, or when a file cannot be read, there
is no id, and the step builds its index and leaves the store alone. The files are read a
second time before an index is stored; one that changed meanwhile is not stored.

**An index is checked before it is stored and when it comes out,** in `VERIFY_OUTPUTS`,
which `CommandNode.run` calls on both ways. A check after `run()` comes too late. A bad
one is dropped, built again and replaced.

| Step | A finished index has | Written down in |
| --- | --- | --- |
| `star_index` | `Genome` and `SA` in the sizes that `genomeParameters.txt` names, `SAindex`, `chrName.txt`, `chrLength.txt`, `chrStart.txt`, `chrNameLength.txt`, `exonGeTrInfo.tab`, `exonInfo.tab`, `geneInfo.tab`, `transcriptInfo.tab`, `sjdbInfo.txt`; `sjdbList.out.tab`, which may be empty | STAR 2.7.11b, `source/`: `Genome_genomeLoad.cpp`, `Genome.cpp`, `Transcriptome.cpp`, `sjdbInsertJunctions.cpp` |
| `hisat2_build` | `.1` to `.8`, all `.ht2` or all `.ht2l` | HISAT2 manual, "The hisat2-build indexer" |
| `bowtie2_build` | `.1` to `.4`, `.rev.1`, `.rev.2`, all `.bt2` or all `.bt2l` | Bowtie2 manual, "The bowtie2-build indexer" |
| `bwa_index` | the FASTA, `.amb`, `.ann`, `.bwt`, `.pac`, `.sa` | BWA 0.7.19, `bwtindex.c` and `bntseq.c` |
| `salmon_index` | `info.json` with a readable format, `index.ssi`, `index.ssi.mphf`, `index.ctab`, `index.refinfo`, `refseq.bin`, `refseq_offsets.json`, `duplicate_clusters.tsv`, and `index.ectab` when `info.json` says so | Salmon 2.3.4, `crates/salmon-index/src/lib.rs` |
| `kallisto_index` | one file whose parts all end inside it; Kallisto does not notice a full disk and exits with 0 | Kallisto 0.52.0, `src/KmerIndex.cpp` |
| `cellranger_mkref` | `reference.json`, `fasta/genome.fa`, `genes/genes.gtf` or `.gz`, and `star/` as for STAR | Cell Ranger 9.0.1, `check_refdata` in `lib/python/cellranger/preflight.py` |

An archive carries a list of its files and the id it was packed under. It is unpacked in
a folder of its own and gets its name only when both agree. A cut-off archive, a foreign
one, or one with a link that leads out is a miss.

**Nobody gets the folder names of the person who built it.** STAR writes its command and
paths into `genomeParameters.txt`; the archive gets neutral names in their place and no
log (`SHARED_CHANGES`, `star_genome_without_paths`). As a net under this, an index with a
text file that still names a folder of the run or of an input is not stored, and the log
says which file.

An id reads `<tool>-v2-<64 hex digits>`; raise `_ID_RULE` when the rule changes. Entries
of the form `<tool>-<16 hex digits>.tar.zst` with one of the names `star`, `hisat2`,
`bowtie2`, `bwa`, `salmon`, `kallisto` or `cellranger` are never read and can be deleted.

A step that is to share its result overrides `reference_cache_id`, names
`TOOL_VERSION_COMMAND` and `TOOL_VERSION_PATTERN`, checks its result in `VERIFY_OUTPUTS`
and gets a row in `tests/execution/test_reference_cache_identity.py`. That test fails for
an input that is neither in the id nor listed as one that does not change the index.

**A program of a tool maker is compared with a checksum.** `external_binary.py`
downloads programs that no conda channel has, and unpacks an archive only when it has
the SHA-256 in `PROGRAM_SHA256`, or for a custom step the `sha256` in its `ENVIRONMENT`.
The bucket holds these archives as they came (`extbin-...`), so one number answers for
both places.

What a key and a note do not see is listed under
[limits: stored results](limits.md#stored-results).
