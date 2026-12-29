// A workflow as it leaves this build as a file: a download, a picture with the
// workflow inside, a link, or what a converter embeds in its export.
//
// Desktop builds from before frames became nodes (commit d5a2a8de is the one
// people have installed) keep frames in a list beside the nodes. Their undo
// history reads that list without a default and their import adds none, so in
// a file without it they cannot add a node or undo. Every file therefore
// carries the list, empty, and this build takes an empty list away again when
// it reads one (legacyGroups.ts). Cloud rows and rooms are read by those builds
// with a default and do not need it.

/** `workflow` with an empty list of groups, or the list it holds kept as it is. */
export function workflowForFile<T extends object>(workflow: T): T & { groups: unknown[] } {
  const listed = (workflow as { groups?: unknown }).groups;
  return { ...workflow, groups: Array.isArray(listed) ? listed : [] };
}
