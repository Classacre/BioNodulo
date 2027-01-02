# Known limits

What the application does not do, does only up to a point, or cannot see. Each line gives the reason where it is not
plain. When you remove a limit, take its line out; when you find one, write it here and not on the page of the part.

## Runs, loops and retries

- **Bypass reads declarations, not meaning.** A step whose first required port is not its data path, or whose first output is
  not what the main input turns into, passes the wrong thing on unless its class declares `BYPASS`.
- A step that a loop and a Try/Catch side by side both reach goes to the loop and gets no value from the branch; of two
  Try/Catch nodes side by side it goes to the one listed first. Two loops side by side are refused instead.
- A report inside a subgraph is made from what is there only when the gap is inside with it. A muted step in front of the subgraph skips
  the whole subgraph, as it does any step that is no report.
- A report names no result that is missing because its step failed and the run went on; only the log and the run's details do.
- A Counter inside a subgraph starts again in every pass, because the state of a loop does not reach into a subgraph.
- **The check compares the types of a link only where both ends name a kind of data it knows** (`bionodulo/workflow/link_types.py`): an
  annotation in the reads of an aligner is a warning. It says nothing where one end is a plain file, a text or JSON, nor between kinds
  that tools often take for each other, such as a table for a BED file. The step itself refuses what it cannot read when the run
  reaches it.
- A step of the catch branch that reads a step of the try branch never gets a value. The check lets it pass; only a warning in the log
  says so.
- A step in the body of a loop or branch is never taken from the store, because a result of one pass is not that of another.
- A dry run names no value for what a port of a subgraph will carry, and says `environment_missing` as a condition: a plan cannot know
  whether a step starts a tool. It says "will run" also for a step behind one without a key, which the run may then take from the store.
- An input for several values that reads from inside and from outside a new subgraph can get them in another order, because inside a
  subgraph the values of its ports come before those of the links.
- A Retry step inside a subgraph cannot try again a step outside it: the engine tries again only the steps of one level.
- `threads` below the number of cores is raised, also an explicit 1. No step can be left out of this.
- A step that a run from before `pass_record.jsonl` left has no record of its passes; there every pass counts.
- Of one run 1,000 events are kept. Those from inside a loop, branch or subgraph go first, so the numbers may have gaps.
- One backend serves a workspace. The list of checkpoints is locked within one process only, so two engines on one workspace can overwrite
  each other's entries.
- **After a restart** only runs that this restart cut off go on by themselves, so that restarts cannot loop. A step that reads a muted one
  keeps such a run from it: a killed run recorded nothing, and nobody guesses.
- **Checkpoints of older versions** say nothing about what they were made from. The app never picks one; a person who picks one gets it
  unchecked, with a warning.
- An index that appears beside an input after a checkpoint was saved is not noticed when a run goes on from it. Nor is a new object
  behind an S3 Download step that gets its bucket or key through a link.
- **A request goes out once more** when a machine takes over a cloud run: HTTP Request, S3 Upload and Notification have no stored
  result, so what they do on a server is done again.
- After a group passes its time limit, Issues can lead to an inner step that was allowed to fail and had nothing to do with it.
- A Sub-Workflow that passes its time limit and does not stop within 10 seconds is broken off, and its own record keeps the state
  "running".
- After a reload the log of a run shows of the steps inside a group or Sub-Workflow only what they noted, not their output. The output is
  still in the folder of the run.

**Stop**

- Long work in a worker thread holds up Stop until it is done, because the thread would go on writing into the folder of a run that has
  ended. S3 Download without credentials is the worst case: the whole file.
- An answer that a step reads with asyncio streams is not broken off; it looks like reading from a program.
- A thread that a step starts in a task of its own (`asyncio.gather`, `create_task`, `loop.run_in_executor`) is not seen, so the step is
  broken off while that thread goes on.
- A job that was handed to NCBI, EMBL-EBI or NVIDIA goes on there.
- The editor shows a stopped step as skipped. A real failure in the moment of Stop is shown as cancelled, without its message.
- When Stop meets a Resource Monitor step while it measures, and "fail on insufficient" is off, the step reads "completed" in a run that
  reads "cancelled". Its answer is not stored.

**Files that broke off**

- A packed file that breaks off stops the run before a step reads it
  ([how](result-cache.md#packed-files-that-break-off)). One that breaks off exactly between two of its parts, or at its very first byte, is
  used. The log of the step has a warning for an empty file and for one that bgzip made. An empty file is not refused, because fastp writes
  one when it has nothing to write.
- A file that a person copied and that is not packed, or is packed with zstd, is taken as it is. Compare its size with the original.
- A download is compared with the length that the server announces ([how](result-cache.md#downloads-that-break-off)). Without one, which is
  rare, only a packed file shows that it broke off.
- Of what a version before this check downloaded, these are not noticed: a plain `.tar` archive that broke off between two of its files, a
  `.gz` file that was unpacked on arrival and broke off exactly between two of its parts, example data that is unpacked (the same) or gets
  renamed columns (the two tables of `deseq2`, wherever they broke off), and a result of S3 Download without the AWS CLI. Force
  the step when in doubt, or clear the execution cache: it is fetched again then.
- In a folder with more than 200,000 files not every packed file is looked at. The log of the step says so.

**Packed files that a program takes for text**

- About 80 programs were given the same file plain and packed. Where one took the packed bytes for text and ended well, its step refuses the
  file ([how](../node-authoring.md#steps-that-hand-on-a-table)). Nobody has tried these: ampliGone, AMRFinderPlus, ARTIC, assembly-stats,
  abriTAMR, autoBIGS, Bakta, BASIL, bctools, bealign, berokka, Binette, Binning_refiner, biom, BiSCoT, bmtagger, callvariants.sh, BUSCO,
  bwameth, Cactus, CAMI AMBER, CAT, cawlign, Cell Ranger, CheckM, CheckM2, CheRRI, chewBBACA, ChiRA, CHROMEISTER, CIRCexplorer2, CNVkit,
  CNVnator, ColabFold, COMEBin, Comet, Compleasm, cooltools, CoverageReport2, cramino, DAS Tool, DeepVariant, DIA-NN, Dorado, dRep, EASTR,
  eggNOG-mapper, EukRep, fARGene, FragGeneScan, FragPipe, Freyja, GAMMA, GATK, GRIDSS, GTDB-Tk, HiC-Pro, HybPiper, InterProScan, iVar,
  Kleborate, Magic-BLAST, mafCoverage, mafFetch, mafFrags, mafGene, Manta, MaxQuant, megahit_toolkit, MELT, modkit, MSFragger, NanoPlot,
  Panaroo, pbsv, Percolator, PGGB, PlasClass, PlasFlow, Platypus, Red, Sage, smoove, sort-bed, StarAMR, Strelka, TrimN, vg, and the steps
  that hand a file to a script in Python or R.
- Of programs that were tried, these inputs were not: the lists of Arriba, the candidate variants of Clair3, a GenBank file for snpEff, the
  training of AUGUSTUS, barcodes for Chromap, taxon tables for DIAMOND, and the genome of jgi_summarize_bam_contig_depths. A file packed
  with bzip2, xz or zstd was given to none of them.

## Stored results

Force the step, or run once with the cache off, when one of these hides a change. The new result then takes the place of the older one.

- **What a server holds.** An input step uses the download it has, and its log says from when; nobody asks whether the address holds
  something else now. The steps that ask a database keep their answer in the same way: NCBI ESearch, NCBI EFetch, NCBI BLAST, GEO Query,
  SRA Fetch, SRA Download, Ensembl Gene Lookup, Ensembl VEP, KEGG Pathway, STRING DB, Open Targets, InterProScan, UniProt Search,
  UniProt Retrieve, PDB Download, PDB Retrieve, AlphaFold DB, PhyloT, EBI Clustal Omega, UCSC Genome Browser and AI Literature Search.
  So do the steps that ask a language model or NVIDIA NIM, because asking again may cost money.
- **S3 Download** asks for the version of the object (ETag) before a stored file is used, with the AWS CLI on the PATH, else without
  credentials. When nobody answers it downloads again in every run. That is so for a private bucket when only the environment of the
  workflow has the AWS CLI.
- **Large files.** A file over 64 MiB, or past 1 GiB for one step, is known by samples, unless it can be edited in the app. An edit between them that keeps the size is not seen.
- **Large folders.** The same past 1,000 sampled files or 32 MiB. Past 20,000 files only their number counts, and the count stops at 200,000
  entries. A file over 2 MiB inside a folder input is known by samples too: a change from outside the app that lies between the samples and
  keeps the size is not seen. An edit made in the app is always seen, except past the 200,000 entries.
- **Files nobody declared:** one that only a script opens or that a command finds with a wildcard, and an index that a tool made beside an
  input.
- **The version of a tool.** A package without a pin counts as any version, so another solve is not seen, and a result does not say which
  version made it. Naming a version makes the step run once more. A result from the system PATH does not say which version was there.
- A step that names no package (Shell Command, or a tool a person installs, such as Cell Ranger) keeps its key when the environment is
  installed.
- Under `auto` a result that was made in the environment is used while the environment is not installed.
- A result with `threads` belongs to a machine with the same number of cores.
- A step that a forced run never came to, because another one failed first, keeps its older result.
- A value from outside that changes by itself inside a loop can be missed behind it, when the file made from it is over 64 MiB.
- A file over 64 MiB that a CWL step makes from typed values alone, without a link, is known by its samples only.

**Steps that run again although nothing changed**

- A group that is fed by an always-run step and holds Select From List, with the steps behind it.
- The step that reads a folder into which the system put a file such as `.DS_Store`: the key of a reader counts every file. The step that made
  the folder stays stored.
- The step that made a picture which another step hands on, when the picture lies beyond the first 1,000 files or 256 MiB of its output
  folder: its content was not noted, and the run writes its workflow into it.

**What the note of a result does not see:** a file that is no output and does not lie in an output folder, such as an index beside an output
file, and what a step wrote outside its folder.

**Shared genome indexes.** The store does not know who made an entry. All workers write with the same key, so the checks find an unfinished or a
foreign file, not one that somebody changed on purpose. Only text files up to 16 MiB are searched for folder names of the builder.

## Environments

- A step that starts a program without `ExecutionContext.run_command` uses neither the environment nor the refusal under `always`. The shipped
  steps use it for their tools; a custom step may not.
- The workflow of a Sub-Workflow step is not in the plan of the workflow around it, because a value names the file. Install does not install its
  tools.
- `requirements` in `bionodulo.toml` are recorded and not checked. Those in a `requirements.txt` are.
- **On a Mac** one tool that does not exist there stops the installation of the whole workflow. Whether that stays is an open choice (D-316). A step
  whose class says that it runs on Linux only (`LINUX_ONLY`) does not stop it.
- Ubuntu 23.10 and later keep a program without a profile of its own from using user namespaces fully
  (`kernel.apparmor_restrict_unprivileged_userns`), so the sandbox of the Python Code step fails there with "Operation not permitted". The
  Linux environment on Windows is not affected: its engine runs as root. The message does not name the reason.
- The Python Code step does not run on a Mac, because its code runs in a sandbox that only Linux has. The tools of the other steps are installed all
  the same. The person is told before the run, and the step refuses to start.
- A Sub-Workflow that holds such a step is not looked into before the run, so nobody is told. Its failure ends the outer run: steps beside it that
  have not started do not run.
- fastp does not stand beside samtools on Apple Silicon, so the RNA-Seq template has no tools there.
- An installation that is broken off ends pixi, but not a program that pixi had started. Until that one ends, the installation can wait for it.
- The search for what a Mac refuses ends at the first group of tools that exclude each other.
- Linux on ARM is refused.

## Steps and commands

- Shell text that a node writes around a value itself is quoted only as well as the node does it. Not covered are quote characters in a value that
  a node writes raw into its own redirection, and content that a node reads from a file while it renders.
- Git Bash turns an argument that looks like one of its own paths (`/tmp/x`) into a Windows path for a program that is not one of Git's. Scripts that
  use `mktemp` depend on it.
- What a person types into Shell Command runs in cmd.exe on Windows while no tool environment is installed, and in Git Bash when one is.
- `PYTHONSAFEPATH` is not set for every Python tool, because it also drops a script's own folder, which some tools need (SPAdes and QUAST are
  candidates). Python 3.10 and older ignore it.
- A tool that starts a helper by a relative name from its working folder is a matter of its node.
- Some steps need a helper script that is not shipped. They stop and name it.
- The HUMAnN step refuses a species profile in which HUMAnN would take another column for the abundance. It goes by the names of the columns or the shape
  of the lines, and lets a profile through in doubt: a table that joins several samples, for example, of which HUMAnN takes one. When no species of the
  profile is in the nucleotide database, the run ends green with the results of the protein search alone, and the log of the step says so.
- The PNG of a chart step has Latin, Greek and Cyrillic letters. Another letter is written as its code, `[U+4E2D]`; SVG and HTML show every
  letter. Where names are too long or too many for the picture, they are shortened with an ellipsis, every second or third one is written, or one
  that would cover another is left out (the names of points, variants, small chromosomes and support values).
- In the SVG of a chart step only Bar Chart shortens and turns its names. In the others a long name can reach out of the picture, and the text
  has the same size in a large picture as in a small one.
- A `lua:` operation of a vcfanno configuration can still print into the output, loop for ever or use up memory. It cannot reach files or load code.
- `seqkit bam --exec-before` and `--exec-after` run a command. The assistant counts such a step as code.

## The app's files and the network

- **The check of the app's own files is not a sandbox.** A command can read what the person can. The check does not see a path in a command or a script,
  one that a tool builds from two inputs, a pattern, a path inside a file, a folder named in a plain text input or one the step writes to, another
  file-system layer over the same disk, or a change between the check and the step's own open. For an input of thousands of names it takes seconds.
- `runs/runs.db` is not among the files it protects.
- The address guard resolves a name before the request, and the request resolves it again. A name server that answers differently the second time is not
  caught. A name that does not resolve is let through, because an operator's proxy may know it.
- `BIONODULO_ALLOW_PRIVATE_EGRESS` never opens loopback, link-local or metadata addresses.
- The NIM steps do not pass the guard, so that a container on this computer can be reached.
- A download record is not signed. Whoever can put two chosen files into the cache folder can forge one; a step with code can do more anyway.
- S3 Download and S3 Upload still take `file://` and `fileb://` for `--sse-c-key` and `--sse-c-copy-source-key`: a binary key can be given in no other
  way.
- S3 Upload sends any file that the engine can read, except the app's own, to the bucket the workflow names.
- `cloudflared`, the Feynman command and the scheduler commands of the HPC steps start with the whole environment of the server, credentials included.
- A report in its sandbox can still load things from the internet. `BIONODULO_CORS_ORIGINS=*` opens the API to every site.

## Cloud runs

- The check for missing files would rather miss one than refuse a good run. It does not see a path in a plain text field, a command, a script or a file,
  nor the steps behind an If or another step that decides while the run goes. It can refuse one good run: a step names a relative path that an earlier step
  writes, without a link between the two.
- A file named inside a longer text is found but not uploaded.
- After a cloud machine is lost, a finished loop or Try/Catch runs again from its first pass and is charged again, unless a Checkpoint step of the
  run's own graph had finished behind it.
- A cloud run that went on from such a checkpoint has no entry in its `run_metadata.json` for the steps before it. Their files are among the results.
- The first lock of a package set stays for good. When a package of it has gone from its channel, somebody has to delete
  `envlocks/<platform>/<environment id>/` in the bucket.
- A line of the worker that repeats is shown less often in a long run, at most 15 minutes apart.
- Editor image and worker image must come from one commit, or a run finds no lock for its environment and is refused before any step.
- The keys of `api_secrets` stay on the computer that holds them. A cloud run is started without them, so a step that needs a key of
  one's own runs locally or gets the key from its own field.
- ROBUST Designer cannot run on the cloud: a machine there has neither its files under `data/` nor the disk for its POD5 file.

## Passwords and masking

**What masking does not reach**

- A tool that prints a password prints it, and a person's own view of a log is not masked.
- A password typed into a field stays in the stored workflow, in its versions and in its runs. An exported picture, a JSON file and a share address leave it
  out ([how](secrets.md#what-leaves-the-app)), but not where neither the catalogue nor a name says that it is one: in a command, a script, a prompt, the body of
  HTTP Request, a note, or a field with a harmless name. File paths stay in all three. Files that an older version exported keep what they hold.
- A shared session hands the whole workflow to everybody in it, typed passwords included. The share dialog says so.
- A value that is no password is asked for again as well when its name says otherwise: a member called `key` in a JSON value, or `db_auth_source` of the Beacon2
  steps.
- A password in a parameter that a subgraph brought from an import cannot be typed again in the editor, which has no field for such a parameter.
- **On the screen** a typed key can still be read in the header and query lists of HTTP Request, in the bulk edit of such lists, in a step whose type is not
  installed here, and in the question for a workflow parameter. Two ordinary inputs are hidden although they hold no secret: `db_auth_source` of the Beacon2
  steps and `secret_key` of Notification.

**A password in a text stays readable** when it has one of these forms. They hold for a shell string and for the text inside one argument.

- A secret that holds a line break is shown from the break on.
- `'NAME=two words'` and `'Name: two words'` in quotes are masked up to the first blank, because such a word may be a whole command
  (`'PGPASSWORD=x psql -h db'`). So is a pair that is not the first thing in a quoted word (`'user=a&password=x y'`).
- The user info of a URL that holds a quote, a blank or an angle bracket.
- The value after an option when it begins with `-` (`--password -x`).
- A bare value with a comma, a name and `=` in it (`--password=a,b=c`) is shown from that comma. In quotes it is masked whole.
- A flag of curl or sshpass and its value in one double-quoted word (`"-ualice:x y"`).
- A password in quotes inside a script that is itself quoted, as text (`bash -c 'curl --user '"'"'alice:x y'"'"' URL'`). The engine masks such a script
  before it quotes it.
- A printed argument list that is cut off is read as text, and so is one printed inside an item of another.
- A password written exactly like a variable (`mysql -p'$ecret99'`), in the forms where a variable stays readable.
- In an `Authorization:` line without quotes a plain word or a number of up to three digits (`Authorization: Token expired` may be a sentence), and code
  (`authorization: request.headers.get(...)`).
- The user name in front of a quoted curl password is read up to 1,000 characters.
- **What no rule names:** a value after `bearer` without the header name; SQL (`PASSWORD 'x'`); a password in the source of a script; a camelCase name in
  front of `=` or `:` (`accessToken: x`); a name that ends in `pass` without a separator (`PGPASS=x`, except `SSHPASS`); `pass: x` without a user on a line
  beside it, with one on the same line (`user=ada pass=x`), with a number or several words behind it; `$pass = "x"` of PowerShell, Perl and PHP; an XML
  element; a `netrc` file; a positional argument of a call; `http -a user:x`; curl's `--cookie x`; a vendor's header without a secret word in its name
  (`Ocp-Apim-Subscription-Key`); `smbclient //srv/share x`; `net use X: \\srv\share x`; `mount.cifs -o user=name%x`; a raw `/`, `?` or `#` in the password
  of a URL.
- `password: yes` is read as a switch.
- A MongoDB password that begins with two dashes.
- **A value on the line below its name** when it goes on over several lines or words without quotes, begins on the line of its name, reads as the next
  setting, is an item of a list, or has a tag or an anchor in front of its block (`password: !!str |`). An `Authorization:` header with its value in a
  block, and a name/value pair in YAML (`- name: DB_PASSWORD` with `value: x` below).
- A `pass:` line behind a list whose name has an anchor or a tag (`roles: &r`, `roles: !!seq`).
- A text whose line ends are written as `\n`, as Python prints one inside an error, is read as one line, except for a JSON object in it.
- **A name/value pair** in an object that follows a masked word without a blank (`Cookie: a=b{"name": ...}`); in a dictionary whose first key is no text
  (`{1: 'a', 'name': ...}`), with the texts of Python 2 (`u'name'`) or with a value such as `<function <lambda> at 0x1>`; in JSON with `//` comments or colour codes
  between its members; in a JSON line that Python quoted, when a password in it holds a quote; in a group of credentials whose first member stands on the
  line of the group's name, behind another line of the log; and, outside a log, in bytes or a call (`{'password': b'x'}`, `SecretStr('x')`). A value of Java
  with a bracket in it is hidden up to the bracket, and without quotes such a value counts in a script only between braces.
- A program behind a logger's name or another word that is not listed (`INFO:root:mysql -px`, `Failed to run mysql -px`), behind a prompt whose folder holds a
  blank, or behind a prompt of several words other than those of zsh (`ada@mac ~ $`).
- Of a password made of a variable and a text in quotes, the text behind the name of a secret (`--password=$PRE"x"`), and all of it when the variable is a
  call (`mysql -p$(cat f)"x"`).
- In a search pattern with an unpaired escaped quote (`grep 'curl -u \"a:' f; mysql -p\"x\"`) that quote pairs with one of the next command, whose password is
  shown (except that of sshpass behind curl).
- Of two addresses joined by `|` in one word the second, and a cookie behind one whose quoted value holds a blank (`a="x y"; sid=x`).
- In a list of addresses the query ends at a comma in front of an address with user info, so the signature in
  `https://h/a?r=1,https://me@h2/x&X-Amz-Signature=S` is shown.

**Hidden although it is no password:** `n_pass=3`, a variable behind an older form (`API_KEY=$KEY`), a word behind the flag in a sentence that names a command
(`Error docker login -p to sign in`).

**In an argument list**

- The argument after a secret option is left alone when it reads as the next option, or is yes, no, true, false, none or null as a whole.
- An argument that begins with a secret's name is masked to its end, also when it is a command for `ssh` (`ssh host 'PGPASSWORD=x psql'`).
- A URL password with `/`, `?` or `#` is found only when what stands before that character is not a host and port.
- The rule of a program does not reach it behind a launcher that is not listed (`srun`, `mpirun`, `parallel`), nor options run together with its flag (`mysql
  -vpx`, `unzip -oP x`, `-NU user%x` of the Samba tools, `sqlcmd -EP x`). Behind `ssh` an option after the host is read as the command. A command given to `ssh` or a
  shell as one argument is read by the text rules. sshpass and curl are known by their word wherever it stands.

**Where a key goes**

- A step that names a stored key as `credential://name` sends it to the address in that step, whoever wrote the workflow. Look at the addresses of a workflow
  from somebody else before you run it. The names of your stored keys are not in it, but usual ones can be guessed.
- In the body of HTTP Request `credential://name` is sent as it stands there.
- A typed key in a header whose name does not say so (`Ocp-Apim-Subscription-Key`) follows a redirect to another host. One named as `credential://name` does
  not.
- The LLM steps call their server through LiteLLM. When that server itself answers with a redirect to another host, the key goes along where it travels in a
  header of the provider (Anthropic, Gemini, Azure). As `Authorization` (OpenAI, OpenRouter and most others) it does not.
- An LLM step whose model name begins with `vertex_ai/` and that names an address of its own can send a Google access token of this computer to that address,
  where the package `google-auth` is installed and somebody is signed in to Google.
- The provider `litellm` without any address sends a stored `llm_api_key` or `LITELLM_API_KEY` to `localhost:4000`, where another step can listen.
- With `BIONODULO_API_CACHE_DIR` and a `cache_ttl`, an answer is stored with its address, the keys in the query included.
- An unknown `credential://name` in the key of an LLM, NIM or NCBI step counts as an empty field: at the service's own address the step takes the key of the
  environment, and an NCBI step goes on without one.

**In a page of a log**

- A value whose name stands on the page before is shown, and so is a page that lies wholly inside a private key.
- The log text of a cloud run is masked as one stream, so a line of a step that ran at the same time may stand between a name and its value.

**Credentials that are known**

- Not known is a password that nobody typed into the run and that the app does not keep: one that a step reads from a file, makes itself or gets over a link.
- For what a program reads: a value that comes into a subgraph through a port with a harmless name and is used as a key only inside. The files and errors of
  the run leave it out.
- A password with a quote in it that is typed under a harmless name into the inputs of a Sub-Workflow step, when the inner workflow puts it into a JSON text.
- Not known either are those of a run that was deleted from the history, also for a run that started from its checkpoint, and of a checkpoint given without the
  id of its run.
- On the website: a password that was taken out of the workflow after the run began, and one typed only into another workflow that a Sub-Workflow step runs.
- A known value in a form that is not looked for: hexadecimal, compressed, one letter on each line, a word of a log between its two halves.
- A value of fewer than eight characters inside a longer text. What the assistant reads hides it only where it is the whole value.

**What the assistant and an MCP host read**

- A secret under a harmless name is shown: a webhook in a field called `url`, a secret in a `.env` file that is hard-linked under another name.
- In a file of `KEY=value` lines `API_KEYS=` does not count as a secret's name, and a file named like `prod.env.local` is read as plain text.
- Asterisks that a person typed beside a credential, or as a password, cannot be told from a mask.
- In two cases a stored credential goes, with a warning: a step written again under the same id with another type, and an `update_node` that clears one parameter
  and writes its `***` into another.
- Some edits need two calls, because a bare `***` reads alike in every secret field: deleting a step with an `api_key` while a copy of another gets `***` there; an
  entry with `***` added to a list, or a step copied inside a subgraph, where the parameter hides a credential; a masked YAML block copied while its step is
  deleted.
- JSON inside JSON is read 100 brackets deep; a deeper one reads `***` as a whole. Under an ordinary name such a `***` is not among the values a run refuses.
- `get_run_outputs` keeps its download links whole, since a masked link does not open.
- How much is read: the assistant the last 256 kB of a run's files; the app 2 MiB of a file; the website 1 MiB of a run's log; `desktop_get_run_logs` cuts a line at
  65,536 characters after masking, and says how many are missing.

## The assistant

- **The check on the card is not a sandbox.** Every run uses its tools with the rights of the app. Two routes to running code stay open for any run that a person
  starts, because no reading of a workflow can see them:
  - a tool that loads code by a name of its own from its working folder (`python -m`), together with a tool that writes a file there;
  - an input that a tool reads as an expression or formula in a language of its own, such as awk, Python or R text a node writes around a value.

  The steps that were found to have one were changed. Tools also read configuration and model files in their own languages, which nobody looks for.
- A provider, model and key of one's own are desktop settings. The hosted editor does not show them and its server always uses the hosted
  assistant, whatever a workflow or a request names. A request can choose only between the models of private AI.
- The "i" in the assistant's field, whose text says where messages go, goes by the settings this page has read. When a
  key of one's own is taken away in another window, the "i" appears here only after a reload. A key of blanks counts as one there.
- Whether private AI answers, the page knows from the website's answer about the credits, which it asks for every five minutes. Until the first answer, and when a
  team has just changed its plan, the "i" can still speak of the free services. The other way round nothing goes wrong: a request that names a
  private model is refused once the plan has ended.
- A message that leaves before that first answer names no model. The editor asks for the account again when the answer is there, and keeps the chat for
  private AI when it was private. When the page is closed before it learns that, the chat is not kept so, and goes to the free services after the plan has ended.
- The desktop app does not know which team the person works in. The website then takes the one with the highest plan of all their teams, and that one pays.
- The text of that "i" shows under the pointer or the keyboard's focus. On a touch screen a tap opens the privacy page at once.
- A listed host that hands a file to another host is refused with it. Figshare does, because its files lie on Amazon S3.
- A model that is newer than the installed litellm has no price and no capability flags there. For a custom or LiteLLM-proxy endpoint a bare name that is not in its
  list needs the prefix `openai/` in the setting.

## Editor and files

- A link that the editor cannot draw is dropped when a workflow is opened, with a message.
- **Older files with one id in several places.** Two steps with one id on one level are not repaired on opening, and the run is refused. A comment whose step was
  deleted can then show on another step with that id.
- Convert to subgraph does not warn about two groups that cannot run: one with a step that uses a workflow parameter, and one that feeds itself through a step that
  stayed outside. The check before a run says it.
- A Filter Rows step that is pasted on another level keeps the old folder names, so it can match no rows.
- The editor cannot tell who wrote a file, so a person's own file also pauses the queue modes. The newest 500 marks are kept.
- A drop takes up to 10 files of 20 MB each.
- The window for files reads the first 32 MB of a file, and of a result of a cloud run at most the first 1 MB where it is over 2 MB (a picture or a page of that size is only downloaded). A table shows at most 600,000 rows. A JSON file that is
  larger, or has more than 900,000 lines when formatted, is shown as text. A PDF and a packed file are not shown, and a folder is only named.
- **Editing files.** Only text files with a known ending and up to 5 MB, and no empty file. The names of the columns are changed in the raw text. A change of account or
  team in another window closes a file of the cloud without a question, and so does the end of the session of the computer. A file replaced on Windows takes the
  rights of its folder, not rights set on that file alone, and a second name of it (a hard link) keeps the old content.
- Of the results of a cloud run that are text of another kind than HTML, CSV, TSV, TXT, JSON and Markdown, VCF and JSON Lines among them, the editor shows at most the first 1 MB. The list of runs has no Preview for them: they open from the step or the Files panel.
- HTML inside a Markdown file is shown as text, and its pictures are never loaded.
- In a chat (ChatGPT, Claude) a text or table that a cloud run left opens with its first 1 MB, without the passwords found in it, and a picture up to 1 MB. A web page and an uploaded file are only downloaded.
- A result is not called outdated when a workflow parameter was changed after the run, or a file that a step reads.
- After a reload, a preview says "not checked" when the record of its run is gone or holds a link the editor cannot read. Another run of the step settles it.
- After a reload, the results of a cloud run say "not checked" on every step that reads an uploaded file, and on those behind it.
- The desktop app shows the results of a cloud run on the steps until it is closed: after a restart it does not list its cloud runs.
- A table or text in UTF-16 or Windows-1252 that a cloud run left is only named on its step, because the website gives the start of UTF-8 files only. After a run on this computer it is shown.
- A table on a step has the room of five rows, also when it has fewer. Which result a person chose to see first is kept in one browser, for the 400 steps used last.
- A pinned step does not make room for the results of the step above it, and a step added from the library or by a drop while others stand lower
  can move down a little to stay clear of them.

## Shared sessions

- In a cloud room nothing shows that an edit arrived. In a room on the app's backend what a viewer writes is never confirmed. A dead connection is noticed after up to
  30 seconds.
- Of two people who change the workflow parameters at the same moment the later write stands.
- The editor remembers what a tab last held in a room for the newest 200 workflows. One that is not among them, or was first shared from this browser, still
  replaces an old room that nobody is in.
- After a page was killed, a host may be asked although nobody changed the room.
- The role of a guest is known for the room they joined last only.
- The app's backend tells a newcomer about others only once they move.
- Cloud rooms have no sharing with a named user.
- Of an edit that somebody else in a session on the app's backend made, the audit log says that it was not the host, and not who it was.
- In a live cloud session the audit log names the person whose tab saved a change first, and says that the entry may hold changes of others. It does not say
  whose. A change of the editor's own assistant that a colleague's tab saved first has no AI mark.
- A run that the app goes on with by itself after a restart is in the run list and not in the audit log.
- The audit log leaves out the title of an Input File step that ends like a file name. A file name without an ending is not known for one.
- A role that an app from before this rule stored counts as one from a link, also when it was given by name: it goes with the next session.
- After the host's page was loaded again, guests stay in the session and its links go on working, although the page shows no session. The next stop of a
  session in that browser, or closing the app, ends them.
- A role the host lowered, and a removal, hold for the person the host knows. Whoever starts the desktop app anew, uses a private window or clears the
  browser comes as a new person and gets the role of the link. Stop collaboration and a new link shut out everybody.
- A restart of the host's app forgets both. An app that lets people in without a link (`BIONODULO_COLLAB_OPEN_ROOMS`) gives them the role of an
  editor again in the next session.
- In a cloud room a guest whose link was cancelled can stay up to 15 minutes. A workflow's links are listed in its Share dialog only: there is no list
  for all workflows of a team, and the end date cannot be chosen there.
- Where the app keeps its public address over a restart (`BIONODULO_PUBLIC_URL`, a tunnel of one's own), a guest of before gets in again after the
  restart, until the host stops the session or makes the next link.
- A guest who may edit can use up the 100 named versions of a workflow on the host's computer. The host can delete them.
- A proposal of the assistant without a record of what it was made from can only replace the workflow as a whole.

## Desktop

- Work done on a temporary address stays with that address, because the browser storage belongs to it.
- `BIONODULO_ACCOUNT_URL` does not reach the backend in the WSL2 mode. An app that is opened under another name than localhost gets no cloud account by itself.
- With local execution on, the app cannot start a tunnel for a shared session.
- There is no local execution on Windows on Arm.
- The AppImage uses the computer's own graphics library (`libEGL.so.1`), as every AppImage does. On a Linux without a desktop it stops
  before its window opens and says so only in the terminal.
