# Shared sessions

A room is a Yjs document that all participants edit. This page says where rooms live, how a tab and a room
come together, and who may do what.

## Two places for a room

An editor is built for one of them (`COLLAB_TRANSPORT` in `web/src/collab/config.ts`, set by
`VITE_COLLAB_PROVIDER=durable-objects`):

| | `local` (desktop, self-hosted) | `cloud` (hosted editor) |
| --- | --- | --- |
| Where the room lives | The app's own backend: `bionodulo/collab/`, `/ws/collab` and `/api/collab/*` | The website's Cloudflare Worker (`wss://<host>/editor`) |
| What a room is | A workflow the host opened a room for (`POST /api/collab/rooms`) | A team's workflow; teammates who open it are in it |
| How a guest gets in | The invite link, through a quick tunnel the host starts (`POST /api/collab/tunnel`) | A share link the website makes (`POST /api/collab/invites`, redeemed by `POST /api/collab/join`), see [two kinds of link](#two-kinds-of-link) |
| How it ends | `POST /api/collab/rooms/end` by the host, see [the end of a session](#the-end-of-a-session-on-the-apps-backend) | With the workflow; a socket closes with 4001 when its token has expired |
| Identity | A guest token of the host (`/api/auth/token`): in the browser that opened the link, in memory in the desktop app | The website session; a guest has the session the invitation gave |
| Room token | The sign-in token, no expiry of its own | 15 minutes, renewed about every 10 by `POST /api/collab/token`; a guest's invitation session lasts one hour |
| Who is in the room | `GET /api/collab/presence` and the room's awareness | The room's awareness only |
| Share with a named user | `POST /api/collab/share`, `GET /api/collab/shares/{id}` | Not offered |
| Versions | Those made in the session that is on, with the role in the room. The host sees all | Those of the saved workflow, for its team |
| Audit log | What was done in the session that is on. The host sees all | That of the saved workflow, for its team |
| Starting point for late joiners | `POST /api/collab/workflows/{id}/snapshot`, once, when the link is created, into an empty room | The room's own stored document |

What versions and the audit log are is on the editor's page ([versions](editor.md#versions-of-a-workflow), [audit log](editor.md#the-audit-log)). The hosted editor's backend serves no
`/api/collab/*` route. Whether the room backend in Python stays is an open choice; taking it out means deleting
`bionodulo/collab/`, `localRoomTransport` and what the left column alone has.

**No stored sign-in goes to a host behind a tunnel,** because that is somebody else's computer: requests take
`collabToken(host)` from `web/src/api/remoteBase.ts`, and a 401 from there clears nothing.

**A room has a protocol number** (`ROOM_PROTOCOL` in `config.ts`). The website gives each number a room of its own, so an old
page never writes into a room it reads differently. To raise it, add the number to the website (`ROOM_PROTOCOLS` in its
`lib/collab/room.ts`) and deploy that first.

## Two kinds of link

**A link of the app's own backend** is an entry in the memory of the host's app. It has no end date and is dead when the host presses
Stop collaboration or closes the app.

**A cloud link** is a row at the website and works without anybody's app.

- It ends 30 days after it was made, or sooner when the request named a shorter time. Links from before that rule have no end.
- It goes on working when the person who made it leaves the team. So the Share dialog of the hosted editor lists the links that work, with
  who made each one and whether they are still in the team (`web/src/collab/TeamShareLinks.tsx`). Everybody who may change the workflow can
  cancel any of them. Only the team asks for that list; a guest does not.
- After a cancel nobody new gets in. Who is in the room is put out when their room token ends, within 15 minutes.
- Whoever opens a link that ended or was cancelled gets 404 and reads that the access has ended.

## The end of a session on the app's backend

A guest's sign-in holds for 24 hours, and the tunnel runs until the app is closed. So Stop collaboration has to take everything
that lets somebody in. For each room it names, `POST /api/collab/rooms/end`

1. drops the invite links;
2. takes back every role that came from a link, also one the host changed meanwhile. A role given to a person by name
   (`POST /api/collab/share`, `given_role` in the table of shares) stays, or comes back if a link had raised it;
3. begins a new session, so nobody but the host sees the versions made until then;
4. closes every socket of everybody else with 4410. A page keeps its session id when it connects again, so several sockets can have the
   same one: `PresenceManager` keeps them all, and only its roster shows a session id once.

- **Which rooms:** those that are open in the editor, and every workflow this browser made a link for and has not ended
  (`web/src/collab/sharedHere.ts`). That list outlives the tab and the page, and the windows of one browser share it: a stop in one ends
  what the other shares.
- **Who may end one:** each sign-in of the host has a new id, so the id that opened the room is not asked for. Whoever reaches the app
  itself may end it, on this computer also when the sign-in has run out. A guest may not, whether through the tunnel or with a guest's token.
  Without the app's own tunnel (`BIONODULO_PUBLIC_URL`, a reverse proxy) guests hold ordinary tokens. There a guest is who has a role in the
  room other than the owner's, or had one that the host took away. Such a guest's editor may name a room of the host when it leaves, because it
  knows the role in the last joined room only. The backend leaves that room alone. A page opened as localhost counts as the host's, so a proxy
  that rewrites `Host` has to send `X-Forwarded-Host`.
- **What was not ended:** the answer names the rooms that were. The editor compares those it made a link for, says which workflow is
  still shared, and offers to try again. Without an answer it names every room it asked about.
- **After a start of the app** all links are dead, but roles stand in `collab.db`. The first link made for a workflow then begins a
  session as well: roles from an earlier link go, except those of people who are in the room at that moment.

The share dialog names the places where the workflow holds a typed password, because whoever opens a link gets the whole workflow.

## The unit in the editor

A session is one unit, `web/src/collab/CollabLayer.tsx`, loaded with Yjs when a session is first asked for. The shell reaches it
only through `web/src/state/collabSession.ts`. Inside:

- `session/useCollabSession.ts`: the session as a reducer (`idle`, `authPending`, `joining`, `active`);
  `session/transports.ts` has the two transports behind one interface.
- `useCollab.ts`: socket and awareness of the tab on screen, and the renewal of the token.
- `roomArrival.ts`: whether a room's content has arrived.
- `roomDocs.ts`: one document for each open tab whose room was opened; `roomSync.ts` binds it to the tab.
- `firstSync.ts`: the decision at the first sync, as one function over facts, and the three-way merge.
- `roomDelivery.ts`: which edits a room on the app's backend has confirmed.
- `awarenessStore.ts`: the only reader of pointers, selections and the list of people.

## The first sync: rules

A room outlives its sessions. So when its content first arrives in a tab, either side may be the newer one, and neither may
simply win. `decideFirstSync` decides, and `RoomSync` carries it out.

- **Nothing is written before the room has been seen.** Until then the person works on the tab as on any other. There is no timer.
- **The content has arrived** once the document covers what the room said it holds and a state request was answered on this
  connection. The first answer alone may be meant for somebody else.
- **Presence is sent before the room is asked.** So of two people who open an empty room together at least one sees the other.
- **Nothing is decided while the room is away,** because the connection is down or another tab is on screen.
- **It is decided once for each document.** The document stays bound to its tab while the tab is open, also over a reconnect.
- **Content is compared by `roomContentId`:** name, steps, links, frames, comments and parameters, whatever the order.
- **Presence never decides which side wins,** only whether a tab may be written into a room without a question. A guest who
  reopens an old link is in an old room.
- **A question** that is closed leaves the tab unbound and the room untouched, and comes again when the tab is back on screen.
  Until a tab is bound it is beside its room, not in it. When content or a stamp settles an open question, it closes by itself. The
  dialog of a link just made is put aside meanwhile (`roomQuestions.ts`).

## The first sync: outcomes

**bind:** both hold the same. **push:** the room takes the tab. **adopt:** the tab takes the room. **merge:** what the tab changed
since a state both shared is applied onto the room; an entry that both changed differently is asked about. When that shared state is
not known, a question takes the place of the merge.

What a tab takes from a room is a change of the room and no step of the person's undo history. Only an empty room without a stamp,
one that nobody ever filled, is taken as a step (`RoomSync.replaceTab`).

| Who | Facts | Outcome |
| --- | --- | --- |
| Anyone | Room and tab hold the same | bind |
| Anyone | The room is empty, and the tab is empty or the person is a viewer | bind |
| Team member or guest (cloud) | The room is empty and stamped at the tab's revision or a later one | adopt; with unsaved edits in the tab: merge |
| Guest (cloud) | The room was emptied and saved so, and the invitation named no newer revision | adopt; with edits in the tab: merge |
| Anyone who may write | The room is empty, nobody else is in it | push |
| Anyone who may write | The room is empty, someone else is in it | Wait up to 3 seconds for what they put in, then decide by the rows for a room with content; without any, the two rows below |
| Guest | The room is still empty, someone else is in it, the tab holds nothing of the guest's own | adopt |
| Anyone else | The same | Question: put mine into the session, or take the session's (mine stays as a copy) |
| Viewer | A room with content | adopt; on the app's backend, with changes of their own in the tab, what the tab held stays as a copy |
| Team member | The room is at the tab's revision or a later one | adopt; with unsaved edits: merge |
| Team member | The room is exactly a saved revision older than the tab's row | push; an empty tab: the question of the next row |
| Team member | The room holds unsaved edits on an older revision, nobody is in it | Question: keep the saved version, use the session's, or keep both |
| Team member | The room has no stamp, nobody is in it | push; an empty tab: adopt |
| Team member | The room has no stamp or holds unsaved edits on an older revision, others are in it | Question: put mine into the session, or take the session's (mine stays as a copy). An empty tab with nothing unsaved: adopt; one that the person emptied: merge |
| Guest (cloud) | The room is exactly a saved revision older than the one the invitation named, nobody is in it | push what the invitation handed over |
| Guest (cloud) | Any other room | adopt; edits typed before the sync: merge |
| Host or guest (app's backend) | The tab is empty, or still holds what it held when it last matched the room | adopt |
| Host or guest | The tab was edited since the room was opened on a tab that the room shared | merge |
| Host | The tab was changed outside the room, nobody is in it, and the room is as this tab left it or was never shared from this browser | push |
| Host or guest | The tab was changed outside the room, otherwise | Question: put mine into the session, or take the session's (mine stays as a copy) |

What somebody puts into an empty room is looked at a quarter of a second later, since the stamp follows in a message of its own.
Whoever filled the room while the tab was there counts as someone in it, also when they have left by then.

## How "newer" is known

`newestOf` in `web/src/features/workflow/newest.ts` is the one rule, for the first sync, the stamp and the save queue. Do not compare
revisions elsewhere.

**In a cloud room** a saver writes a **stamp**, `meta.saved = { revision, content }`: the revision of the saved row and the
`roomContentId` of what was saved. A room whose content has that id is exactly that revision; any other content is edits made since. A
team member's tab writes it when a save is confirmed while the tab is bound. A revision that the tab only took over (the one it had
when it bound, or one read after a refused save) stamps the room only while the room holds exactly that content.

A guest who fills a room writes one too: the revision that the invitation named, or else a mark that says no saved revision can be
named (`markRoomUnsaved`). A room without any stamp would count as left behind, and the next team member's row would replace the guest's
work. Worker and website know nothing of the stamp.

**After a refused save** a tab that is then bound to its room is out of the conflict only when the room's stamp names exactly the
revision of the row (`CloudSaveQueue.settleWithRoom`, `stampedAt`). With a later stamp the conflict stays until the next one: somebody
with a changed client could have written it. A row that was saved outside the room stays a conflict.

**On the app's backend** there are no revisions. The editor remembers for each workflow what its tab last held in the room (`RoomDocs`,
in this browser, for the person signed in): `matched`, which the room is known to hold too, and `unconfirmed`, where it had not
confirmed the last edit. A room that holds exactly the second had got the edit after all. So a tab that comes back unchanged is still
the room's tab, and a host who comes back alone is asked before anything a guest did is replaced.

## What the room has confirmed

A socket that reads connected does not show that an edit arrived. An answer does: the app's backend handles the messages of one socket
in order and answers a state request only to the one who sent it, so the answer to a request sent after an edit shows that the room
holds the edit. The editor asks 250 ms after an edit, when the room has synced, and every 10 seconds. An edit that was not confirmed when the page
closed counts at the next session as a change outside the room.

In a cloud room no answer is taken for that sign, because the Worker is deployed apart from the editor and an older one answers
everybody. Nothing there needs to know: a team member's tab is judged by its row, a guest's by the invitation. Work that a session has
not received counts as not stored.

## Roles

**The role a host gave stands** (`_standing_roles` in `bionodulo/api/collab_runtime_routes.py`). When the host gives somebody a lower role
than they had, or lets somebody in again after a removal, that role is the most an invite link gives this person in this workflow, until the
host gives them another one. It is kept where the removals are, in the memory of the app, so it outlives Stop collaboration and holds for the
next link too. Everybody else gets the role of the link, also somebody who came by a viewer link or was given a role by name before.

The rule goes by the person's id at the host. A browser keeps that over a reload. The desktop app would get a new one each time a
`bionodulo://` link is opened, so it remembers the guest sign-in for the address and the workflow while it runs (`keptGuest` in
`web/src/api/remoteBase.ts`) and only asks the person whether they want to join. It is never stored and never sent to another address.
A host that answers it with 401 gets a new name instead; a 403 is the host's decision about this person and stays.

**Close codes of the app's room socket:**

| Code | When | What the editor does |
| --- | --- | --- |
| 4401 | No valid sign-in | Ends the session with an error |
| 4403 | Removed, or no role | Ends the session with an error |
| 4410 | The host ended the session | Ends the session and says so |
| 4411 | The role changed, by the host or by an editor link that a viewer opened | Connects again by itself and asks for the role |
| 4429 | Too many edits at once | Connects again by itself |

A socket keeps the rights it was opened with, so a change of role has to close it. An editor that does not know a code connects again; a host
from before 4411 sends 4403 for both.

The host can change a guest's role at any time. The editor asks for the role at every connection (`askRoomRole`) and keeps it in one
place, `joined.role`. Read it when it is needed; never keep it in a constant. The room does not count as synced before that answer, 3
seconds at most. When somebody is found to be a viewer now and has something the room is not known to hold, the document is dropped, the
tab takes the room, and what was theirs stays as a copy.

Joining a room never changes a tab that holds work (`openRoomTab`): the room's workflow goes into the open tab of that id, into a blank
tab, or into a new one. An open tab of that id with other content keeps it under a new id. Somebody who may only view gets files,
templates and proposals in a tab of their own.

## Content, undo and proposals

Content of a room reaches a tab only through `updateWorkflowFromRoom`. Workflow parameters are one value of the room, `meta.parameters`;
comments are its map `comments`. The host's snapshot at "Create link" is sent with `only_if_empty`, so a second link does not replace what
guests did meanwhile.

**Undo takes back what the person did, not what the others did.** What the room changes is no step; the history goes along with it
(`roomSteps.ts`). Undo and redo take a step entry by entry. A step or link that somebody else changed since stays as they left it, and a
message says so. A template, an import or a restored version is one step, as outside a room.

**A proposal of the assistant** is a whole workflow, made from the one the message was sent with (`madeFrom`). In a room, and in any
tab that changed since then, Apply works only what the proposal changed into the tab as it is now
(`web/src/features/templates/applyInRoom.ts`), and asks where both changed the same thing.

What does not work is listed under [limits: shared sessions](limits.md#shared-sessions).
