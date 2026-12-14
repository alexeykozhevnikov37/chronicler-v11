# Chronicler: System Specification (v11)

A Python desktop application that advances an imaginary world through time with the help of a language model, stores it in a git repository and reports it to the user as narrative history.

This document stands alone. It does not describe or refer to the code written for v10, with one exception: the desktop application (§13) keeps the screens of the existing one, and that section says what changes in them. All numbers are starting values to tune and live in configuration (`Limits`, §11).

---

## 1. Purpose and scope

On each user action the application moves the world forward by a span of time, applies a user decree, or answers a question. One model, the Chronicler, does all the judging and all the writing. All state of one world lives in one git repository.

- History is sweeping, not character-driven, and it is the history of a whole world: politics is one of its seven aspects (§4).
- Each world is its own git repository. The application opens one world at a time.
- Each world sets a magic level: `none`, `low`, `medium` or `high`.
- Invariant: nothing is told to the user that is not recorded in the repository when the action ends.

---

## 2. Design principles

1. **One home for each fact.** A fact is in exactly one of three stores (§4), chosen by one test: does it stay true, is it true now, or is it over.
2. **One writer.** Only the Chronicler model writes the world, through tools. There are no sub-agents, no requests between agents and no audit.
3. **The model sees what it may contradict.** The whole knowledge base and the whole current events chronicle are in every call that writes. Only history is read on demand.
4. **History is only added to.** A history entry is never changed or deleted. A correction is a new entry.
5. **Code first.** Everything mechanical is done by the application. The model is called only where judgment is needed (§12).
6. **Git is the ledger.** Every state-changing prompt ends in a tag, and in a push when a remote is configured. Undo is a reset to the previous tag.
7. **Rules are enforced in code where they can be.** What the model may read and write is checked by its tools; formats and caps are checked by the lint.

---

## 3. Actors and terms

**The app** is the code. It owns the loop, every git operation, the limits, the lint, the history file, the read counts, the choice of the history entries handed to a call, and recovery.

**The Chronicler model** is every model call. There is one role. Its calls are listed in §12.

| Term | Meaning |
|---|---|
| Prompt | One user action: Observe, Intervene, Explore, Undo or Genesis. State-changing prompts are numbered and tagged `P-NNNN`. |
| Span | A length of time in years, months and days, entered by the user or chosen by the Chronicler model. Never zero. |
| Step | One user action that moves time (Observe or Intervene). It is one Chronicler call covering the whole span. |
| Decree | A fixed fact stated by the user in an Intervene action. The Chronicler works out its consequences and does not question it. |
| World note | A standing wish of the user about how the world is run or told. Kept in `world_notes.md` (§5.6). Not a fact of the world. |
| Knowledge base | The topic files that hold what is true of the world and stays true (§5.2). |
| Current events | The one file that holds what is happening now (§5.3). |
| History | The append-only file of what was true or happened and is over (§5.4). |
| The Unknown | What the world deliberately leaves undefined, listed as boundaries in the knowledge base (§5.2). |
| Inquiry | A pause inside a step in which the Chronicler asks the user what happens when events cross a boundary with the Unknown (§8.4). |
| Register | The user's setting between Realistic and Mythic (§9). |
| Narrative | The text shown to the user as the result of a step, stored as a chronicle entry (§5.5). |
| Message | One user action as shown in the Chronicle panel, with the Chronicler's response (§13). |

---

## 4. Where a fact lives

| Store | Holds | Test |
|---|---|---|
| Knowledge base | How the world is and works: lands, peoples, states, faiths, magic, crafts, institutions, lasting relationships, standing decrees | It will still be true after an ordinary step. Only a large event or a decree changes it. |
| Current events | What is happening and how things stand now: wars under way, reigns in their present state, crises, moods, and every figure that moves (headcounts, prices, army sizes, rates, shares) | It is true now and an ordinary step may change it. |
| History | What happened and what used to be true | It is over, or it has been replaced. |

Rules:

- The knowledge base holds no statistics and no volatile values. A fixed measure is allowed, such as the height of a mountain or the length of a year.
- A fact appears in one store only. When a step ends something in current events, the Chronicler removes it there and adds a history entry. When a step changes a fact of the knowledge base, the Chronicler edits the knowledge base and adds a history entry for what used to be true.
- Not everything that ends deserves an entry. The Chronicler records what a later question or a later step could need.
- The knowledge base does not restate what `world.yaml` says.

**The aspects of a world.** A world has seven aspects: the land (regions, waters, climate, what lies in the ground); the peoples (who lives where, settlements, headcounts, how ordinary people live); the economy and techniques (goods, routes, markets, what people know how to make); the culture (faiths, languages, customs, learning); the powers (states and other bodies that decide, and how each rules); the conflicts (wars, feuds, tensions); and magic, as far as `world.yaml` allows it. For each aspect the knowledge base says how it is and works, and `current.md` says how it stands now, with its figures. Genesis writes every aspect (§8.8), a step moves every aspect or finds it quiet (§8.3), and the narrative joins them (§9). The prompts hold this rule; the lint cannot check it.

---

## 5. Repository and documents

### 5.1 Layout

Each world is a git repository in a folder `<world>/` inside the worlds home (default `~/Chronicler/worlds`). The world's id is its name in lower case with every run of characters other than letters and digits replaced by `-`.

```
<world>/
  .git/chronicler/        the app's local files, never committed: messages.jsonl (§13.4),
                          genesis-debug.json, the lock file
  world.yaml              immutable (§5.7)
  world_notes.md          the user's standing notes (§5.6)
  state.yaml              date and last span (§5.8)
  genesis/                premise.md, the premise image if any, questions.md, sheet.yaml
  knowledge/              topic files, boundaries.md among them (§5.2)
  current.md              the current events chronicle (§5.3)
  history.jsonl           the history (§5.4)
  history_reads.yaml      how often each history entry was read (§5.4)
  chronicle/              P-NNNN-<date>.md, one narrative per step (§5.5)
```

Text files are UTF-8, use `\n` and end with a newline. Paths are POSIX-style and relative to the world folder.

The app and the model's tools write straight into the working tree of the repository. There is no second worktree and there are no call branches: a call that fails is undone by resetting the tree to the last tag (§8.6).

Git refs:

| Ref | Meaning |
|---|---|
| `master` | The ledger. Only the app commits to it and pushes it. The name is configurable. |
| `P-NNNN` | The end of a state-changing prompt. |
| `rewound/P-NNNN` | A prompt that was undone. |
| `abandoned/<hash>` | Work of an unfinished prompt, kept when the repository is reset. |

Prompt numbers are never reused: the next number is one more than the highest among `P-` and `rewound/P-` tags. The remote is optional: when the repository has the configured remote (default `origin`), it is fetched at the start of a prompt and pushed at the end of a state-changing prompt. The app never adds or removes remotes.

**Dates.** Every stored date has the form `Y-MM-DD`, for example `431-06-12`, where `MM` is the month's position in the world's calendar. A date before year 1 has a leading minus (`-44-03-15`); only history entries may carry one. There is no year 0. A year is the sum of the months' days; there is no leap rule unless the calendar defines one. Adding years or months keeps the day of the month, clamped to the month's length.

### 5.2 Knowledge base

A folder of Markdown files, `knowledge/<name>.md`. The Chronicler decides which files exist, names them and moves text between them. `<name>` is lower-case letters, digits and `-`, and not a name Windows takes for a device (`con`, `prn`, `aux`, `nul`, `com0` to `com9`, `lpt0` to `lpt9`).

- **Format:** the first line is `# <Title>`, the second a line of at most `Limits.kb_description_chars` (200) that says what the file covers. The rest is free Markdown.
- **Caps:** at most `Limits.kb_files` (40) files, each at most `Limits.kb_file_chars` (20,000) characters, and `Limits.kb_total_chars` (200,000) in all. At a cap the Chronicler shortens, merges files, or moves what is over to history, in the same call.
- **Loading:** every call that may write is given every file in full, in order of file name.
- **`knowledge/boundaries.md`** always exists and cannot be deleted. It lists the Unknown: one line per boundary, `- [b-NN] <what is left undefined>`, at most `Limits.boundaries_max` (15); at the cap the Chronicler merges two related boundaries before it adds one. It is created at Genesis as `# Boundaries\nWhat this world deliberately leaves undefined.\n` and may be empty of lines. Besides its two first lines and blank lines it holds boundary lines only. A boundary leaves the file when the user answers an Inquiry about it by defining what is true (§8.4); a decree may also define it.
- **Standing decrees** are ordinary knowledge: the Chronicler writes a decree that is meant to last into the file it belongs to.

The lint checks names, the two first lines, the caps, and the form of the boundary lines. It cannot check that a file holds no moving figure; that rule is the prompt's.

### 5.3 Current events

One file, `current.md`, rewritten or edited by the Chronicler in every step.

```
Current as of 431-06-30.

## Ongoing
- Karth: besieged by the League since spring
- The Grey Fever: spreading along the river towns

## Karth
...
```

- **Header:** the first line is `Current as of <date>.` After a step it carries the last day of the step's period.
- **`## Ongoing`:** the first section. Each line is `- <subject>: <what>`, at most `Limits.ongoing_chars` (200) characters, at most `Limits.ongoing_max` (20) lines, the most important first. The status line of the World screen shows the first `Limits.ongoing_shown` (7) (§13.3).
- **The rest** is free Markdown under headings the Chronicler chooses. It holds the present state of things and the moving figures.
- **Cap:** `Limits.current_chars` (40,000) characters. At the cap the Chronicler moves what is over to history and shortens the rest.
- **Loading:** every call that may write is given the file in full.

The lint checks the header, its date, the Ongoing section and the cap.

### 5.4 History

`history.jsonl`: one entry per line, each a JSON object. Lines are only ever added at the end.

| Field | Content |
|---|---|
| `id` | `h-NNNNNN`, given by the app in order |
| `about` | 1 to `Limits.history_about_max` (8) labels: what the entry is about. A label is lower-case letters, digits and `-`, at most `Limits.label_chars` (40) characters: the name of a place, people, state, person or theme (`karth`, `grey-fever`, `trade`). |
| `from` | The date it began or became true. May be `null` when it is not known. |
| `to` | The date it ended or stopped being true. For a single event, the same as `from`. Never before `from`, and never after the current date: the last day of the period in a step, the date of `state.yaml` in Explore, the start date at Genesis. |
| `summary` | At most 150 characters (`Limits.history_summary_chars`). It must be understandable alone. |
| `description` | At most 1000 characters (`Limits.history_description_chars`). |
| `recorded` | The world date when the entry was added; filled by the app |
| `prompt` | The prompt that added it (`P-NNNN`); filled by the app |
| `replaces` | Optional: the id of an earlier entry that this one corrects or completes. The earlier entry must exist and must not already be replaced; to correct a correction, replace the newest entry of the chain. |

- **No update, no delete.** The model has no tool that changes or removes an entry. When the record of the past must change, it adds a new entry, with `replaces` when it stands in for an earlier one. A search leaves out an entry that a later entry replaces, unless asked for it by id.
- **Labels.** The app keeps no separate list: the labels in use are those in the file. Each call is given the labels in use with the number of entries of each, the most used first, at most `Limits.labels_shown` (300), so that the Chronicler reuses a label instead of inventing a second one for the same thing.
- **The lint** checks that the difference of a prompt only adds whole valid lines at the end of the file.

**Read counts.** `history_reads.yaml` maps an entry id to the number of times the model read the entry in full (`history_read`, §7). The app raises the count by one for each id on every such read, in a step and in Explore. An entry never read is absent from the file. Finding an entry by filter, or being handed its summary at the start of a call, is not a read. The file is committed with the prompt, so Undo takes the counts back with it. An Explore that changed nothing else commits nothing (§8.5): its reads are kept in `.git/chronicler/pending_reads.yaml` and added to the file in the commit of the next state-changing prompt.

**Entries handed to a call.** At the start of a step or an Explore call the app picks at most `Limits.history_prefetch` (40) entries in code and puts one row for each into the input: `id`, `about`, `from`, `to`, `summary`. The order of choice:

1. entries with a label that occurs in the user's text (the decree or the question) or in `current.md`, the most recent `to` first. A label occurs when its words stand there as whole words in the same order, ignoring case, with a hyphen of the label matching a hyphen or a space (`grey-fever` matches "Grey Fever");
2. the entries added by the last `Limits.history_recent_prompts` (3) prompts, the newest first;
3. the entries read most often, by the read counts.

The list is filled in this order until it is full; an entry is listed once, an entry that a later one replaces is left out, and a tie goes to the higher id.

The model skims these rows, reads the ones it needs by id, and searches for more with a filter.

### 5.5 Chronicle

`chronicle/P-NNNN-<date>.md`: the narrative of one step, as the Chronicler returned it, with a frontmatter of `prompt`, `period` (`from`, `to`) and `headline`. Entry 0, `chronicle/P-0001-<start date>.md`, holds the prolog from the confirmed Genesis sheet. Chronicle entries are a record of what the user was told. They are not a store of facts: a call is given the last `Limits.chronicle_given` (2) for continuity of voice and may read older ones, but a fact counts only when it is in one of the three stores.

### 5.6 `world_notes.md`

The user's standing wishes: how new things are to be named, what to dwell on, what to avoid. Empty by default.

- **Format:** one note per line, `- [n-NN] text (source: P-NNNN)`. At most `Limits.notes_max` (30) notes of `Limits.note_chars` (200) characters each.
- **Writing:** the app writes it in code from the notes that Intake returns (§8.2), or at Genesis from the confirmed sheet. A later note may replace an earlier one.
- **Reading:** every Chronicler call is given the whole file.
- **Standing:** a note never overrides `world.yaml`, the knowledge base or a decree.

### 5.7 `world.yaml`

Written once at Genesis by the app, from the confirmed sheet, and immutable: any change fails the lint.

| Field | Content |
|---|---|
| `name` | The world's name |
| `known_world` | `true` when the world is a known world or a copy of one, else `false` |
| `magic` | `none`, `low`, `medium` or `high` |
| `magic_notes` | Free text that refines the magic level |
| `start_date` | The first date |
| `calendar` | `months`: an ordered list, each with `name` and `days`. `seasons`: a list, each with `name` and the months it covers. |

### 5.8 `state.yaml`

Written by the app only.

| Field | Content | Updated |
|---|---|---|
| `date` | Current in-world date | End of each step |
| `last_span` | The span of the last step, as `years`, `months`, `days` | End of each step |

---

## 6. The input of a call

Every call starts its system prompt with the text for the user's measuring system (`prompts/Units-SI.md` or `prompts/Units-US.md`, §13.1), followed by the prompt of the call kind (§12).

A call with tools (step, Explore, the Genesis world call) is then given:

1. a second system block with `world.yaml` (without the world's name, §8.8) and every knowledge file;
2. the input, as one message: the call kind; the current date and, for a step, the period; the register (§9); `world_notes.md`; `current.md`; the last two chronicle entries; the user's text (the decree or the question), if any; and, except at Genesis, the history rows the app picked and the labels in use (§5.4).

Prompt cache. A request has three cache breakpoints: the end of the system prompt (lifetime `PROMPT_CACHE_TTL`, one hour); the end of the second system block (the same lifetime; the knowledge base changes little from step to step); and the end of the conversation (five minutes), which moves forward with every request. The second block and the input show the files as they were when the call started. The tools work on the files as they are now: `read_files` returns the current text, and `replace_in_files` matches against it. The prompts tell the model to read a file again before it edits one it has already changed in the call.

---

## 7. Tools

The model reaches the world only through these tools. Tool schemas are strict. A refused call returns an error result the model can react to; every refusal is logged (§13.1).

| Tool | Behaviour | Step | Explore | Genesis |
|---|---|---|---|---|
| `read_files(paths)` | Returns `{files, errors}` for knowledge files, `current.md` and chronicle entries. At most `Limits.tool_batch_files` (40) paths. | ✓ | ✓ | ✓ |
| `list_files(folder)` | `knowledge` or `chronicle`: one line per file; for a knowledge file its path and description. | ✓ | ✓ | ✓ |
| `write_files(files)` | Writes whole files, each `{path, content}`: knowledge files and `current.md`. All or nothing; the error names every bad entry. | ✓ | ✓ | ✓ |
| `replace_in_files(edits)` | Each edit is `{path, old_text, new_text}`; `old_text` must occur exactly once. The edits of one file are all or nothing; each file succeeds or fails on its own. | ✓ | ✓ | ✓ |
| `delete_files(paths)` | Deletes knowledge files. Refuses `knowledge/boundaries.md`. | ✓ | ✓ | — |
| `history_find(about, from, to, text, limit)` | Every filter is optional; at least one must be given, and an entry must pass all that are given. `about`: entries carrying any of these labels. `from`, `to`: entries whose time overlaps this range; an entry with no `from` counts as reaching back without end. `text`: words that must all occur in the summary or the description, ignoring case. Returns rows of `id`, `about`, `from`, `to`, `summary`, the most recent `to` first, at most `limit`, itself at most `Limits.history_find_max` (50), and the number of matches left out. Not a read. | ✓ | ✓ | — |
| `history_read(ids)` | Returns the whole entries, at most `Limits.history_read_batch` (20) ids. Raises the read count of each (§5.4). | ✓ | ✓ | — |
| `history_add(entries)` | Adds entries, each with `about`, `from`, `to`, `summary`, `description` and optionally `replaces`. All or nothing; the error names every bad entry. Returns the new ids. At most `Limits.history_add_batch` (50) entries. | ✓ | ✓ | ✓ (known world only) |
| `ask_user(brief, options)` | Raises an Inquiry (§8.4) and returns the user's answer. | ✓ | — | — |
| `clarify(question)` | Asks the user one clarifying question (§8.5) and returns the reply. Once per call. | — | ✓ | — |

There is no tool that changes or deletes a history entry, and none that writes `world.yaml`, `world_notes.md`, `state.yaml`, `history_reads.yaml`, `genesis/` or `chronicle/`.

`write_files` and `replace_in_files` store every file with `\r\n` and `\r` turned into `\n` and with one trailing newline. `read_files` and `history_read` answer item by item: the ones found are in `files` or `entries`, each other one is named with its reason in `errors`, and only the history entries found count as read. No tool follows a link (a symlink or a junction) that leads a path away from its own place in the world: such a path is refused. `delete_files` is all or nothing.

Limits enforced by the tools:

- A call is stopped after `Limits.max_turns` (50) model turns without a final answer.
- Text that the model has written leaves the conversation: after a `write_files` batch succeeds, the app replaces the `content` of each entry in the recorded tool call with a short note that gives its length; the paths stay. A rejected batch keeps its text.
- An answer cut off at the token limit is asked again; nothing of a cut-off tool call runs. At the third cut-off of a call (`Limits.cut_off_retries`, 2) the call fails.

---

## 8. Processes

### 8.1 Every prompt

1. **Lock.** A lock file in `.git/chronicler/` makes a second app process on the same world refuse to open it.
2. **Guard.** Fetch the remote, if any. `master` must be at the latest live `P-` tag with a clean tree. Otherwise the unfinished work is tagged `abandoned/<hash>` and the repository is reset to the tag. Commits the app did not make are never discarded; they block the prompt: the action ends with a message that names them, and the user removes them with git.
3. **The action.** The user picks it on the World screen; nothing typed is routed by a model.

| Action | Handling | Model calls |
|---|---|---|
| Observe, span given | Step | Step |
| Observe, span left to the Chronicler | Step | Span choice, step |
| Intervene | Step with a decree | Intake, span choice when the span is left to the Chronicler, step |
| Explore | §8.5 | Explore |
| Undo | §8.7 | None |

**Span.** The user enters years, months and days as whole numbers. A span of all zeros is never valid. The span is at least `Limits.span_min_days` (1 day) and at most `Limits.span_max_years` (1,000,000 years); a longer one is refused with "The time span is too long" and nothing runs.

**Span choice** is one call without tools, with a structured answer `{years, months, days, reason}`: short while much is happening, long in quiet times. It is given `world.yaml`, `world_notes.md`, `current.md`, the last two chronicle entries and, for an Intervention, the decree text. A span outside the limits is clamped by the app.

### 8.2 Intake of an Intervention

One call without tools, given `world.yaml` (without the world's name, §8.8; span choice likewise), `world_notes.md`, `knowledge/boundaries.md`, `current.md` and the user's text. Its structured answer says:

- `status`: `accepted`, `declined` (the text contradicts `world.yaml`, for example magic in a world without it) or `unclear` (the text cannot be read as a definite statement of what is true, or as a wish);
- `decree`: the decree text, if the user stated a fact;
- `notes`: each note's text and the id of any note it replaces, if the user stated a standing wish;
- `reason`: one or two sentences for `declined` and `unclear`.

`declined` ends the prompt with the reason as the message's response. `unclear` returns the Intervene input with the user's text and the reason as the error; an `accepted` answer with neither a decree nor a note is treated as `unclear`. Either way nothing is written.

Notes are written by the app in code, into the working tree; they are committed in the one commit of the step, so a step that fails takes its notes with it and its message shows the failure only.

The rules of the writing: a replacing note takes the place and the id of the note it replaces, any other gets the number above the highest in the file, and each carries the number of this prompt as its source. While a note is empty or too long, `replaces` names no existing note, or the file would pass its cap, the app sends Intake's answer back with the errors, like any invalid answer: at most `Limits.answer_corrections` (2) times. The response confirms each note in one line before the narrative: `Noted: <text>` or `Note n-NN replaced: <text>`. Text that is only notes runs the step as an Observe of the same span.

A decree is never checked against the knowledge base. A decree wins: where it contradicts what is known, the step call changes the knowledge base and records what used to be true in history.

### 8.3 Step

One Chronicler call with tools (§6, §7), covering the whole span, whether it is a day or a century.

1. The app writes the notes of this prompt, if any (§8.2), and builds the input. The period runs from the day after the current date to the current date plus the span.
2. **The call.** The Chronicler decides what happens in the period, in keeping with `world.yaml`, the knowledge base, the current events, the decree and the world notes, and scaled to the length of the period; a quiet period is a valid result. It goes through the seven aspects (§4) in the order in which causes run (land, magic, peoples, economy, culture, powers, conflicts), lets each take in what the ones before it did, and then lets what powers and wars did fall back on the others. The prompt gives the normal amount of change for each length of period and the common causes of each aspect, and the rules by which the world grows more particular with every step (specific named things, a cause in the files for each, ties to what exists, loose threads without plots). A decree does not crowd out the rest of the world. Where the files leave an aspect thin, the step fills what the period touches. Through its tools it:
   - reads the history it needs;
   - updates `current.md` to the last day of the period, in every aspect, with each figure worked out again for the whole period;
   - adds a history entry for what ended or was replaced (§4);
   - edits the knowledge base where a fact of it changed, or where something new that will last came into being;
   - applies the decree as a fixed fact;
   - raises an Inquiry when events cross a boundary (§8.4).
3. **The answer.** The final message is one JSON object, checked against a schema: `headline` (one line of 1 to `Limits.headline_chars`, 140, characters) and `narrative` (1 to `Limits.narrative_words`, 1500, words; §9). An invalid answer is sent back with the errors, at most `Limits.answer_corrections` (2) times.
4. **Lint.** The app lints the working tree (§10). On errors the call continues in the same conversation with the errors, at most `Limits.lint_revisions` (3) times.
5. **End.** The app writes the chronicle entry, sets `date` and `last_span`, commits everything as one commit, tags `P-NNNN`, pushes when there is a remote, and shows the narrative as the message's response. When writing, committing or tagging fails, the tree is reset to the last tag, the user is told why, and the world stays at its date. When only the push fails, the step stays saved: the narrative is shown with a warning that gives the git error and asks the user to push with git before the next action.

The commit subject is `[<world>] P-NNNN <date> | <headline>`.

### 8.4 Inquiry

The Unknown is what the world leaves undefined on purpose (§5.2). When the events of a step would cross one of its boundaries, so that the step cannot go on without a fact that only the user can give, the Chronicler asks. It decides everything else itself: an event that is merely large, or a detail that is merely missing, is no reason to ask.

1. The model calls `ask_user` with the boundary id, a brief of at most 3 sentences that ends with the question, and three options of at most `Limits.option_chars` (200) characters, worded in world terms: two different definitions of what is true, and a third that says, as a statement about the world, that what was about to happen does not happen and the matter stays undefined.
2. The World screen shows a choice block (§13.5): the user's own text, which cannot be empty, and the three options. While the block waits, no other action is offered.
3. The tool's result is `{choice, text}`: `choice` is `own`, `1`, `2` or `3`, and `text` is the user's text or the text of the option. The Chronicler applies it as a fixed fact. For a definition (the user's text or one of the first two options) it writes what is now true into the knowledge base and removes the boundary line; it adds a new boundary line for an unknown that the answer opens. For the third option the boundary stays.
4. The call goes on.

At most `Limits.inquiries_per_step` (2) per step, and one per boundary; a further `ask_user` is refused with an error that tells the Chronicler to steer events away from the boundary. While the block waits there is no waiting text.

The pause exists only in the running call: nothing is committed or tagged for it. If the application is closed while the block waits, the step is abandoned like any unfinished work (§8.1), and the message is marked as abandoned. The brief and the options are stored only in the message log; an option reaches the repository only when the user chooses it.

### 8.5 Explore

No time passes. The user's text cannot be empty. One Chronicler call with tools answers it.

- The Chronicler answers from the three stores, reading history as it needs. What the world can answer, it answers, across the aspects the question reaches (§4) and with causes. A detail it establishes follows the rules by which the world is built: specific, caused, tied to what exists.
- Where the present state of the world lacks a detail the answer needs, it may establish the detail: it writes it into the knowledge base or `current.md`, and may add a history entry for a detail of the past. It never contradicts what is recorded, never moves time, and leaves the header of `current.md` as it is.
- A question that touches the Unknown is answered as not established, with the remark that the user can settle it by stating it in an Intervene action. A question about what will happen is answered as something only the passing of time will tell.
- When it cannot tell what the question is about, it may call `clarify` once.
- The final message is one JSON object: `reply` (at most `Limits.reply_words`, 800 words; in the world's voice and the register, §9) and `established`, a list of the details it newly wrote, each one line. The response shows the reply and then the list under "Newly established:".

After the call the app lints as in a step. `established` is non-empty exactly when the call changed a knowledge file, `current.md` or the history; a mismatch is sent back as a lint error. If the call changed one of them, the app commits (the read counts with it), takes a prompt number, tags and pushes; Undo then takes this Explore back. The commit subject is `[<world>] P-NNNN <date> | Explore`, and no chronicle entry is written. If it changed none of them, nothing is committed, the message takes no prompt, and the reads of the call wait for the next commit (§5.4). When writing, committing or tagging fails, the tree is reset to the last tag and the user is told why. When only the push fails, the result stays saved: the response is shown with a warning that gives the git error and asks the user to push with git before the next action.

### 8.6 A call that fails

A call fails when the turn guard stops it, its answer is still invalid after its corrections, the lint still fails after its revisions, the answer was cut off too often, or a request to the API fails after its attempts.

A request that does not reach the API, loses its connection, or is answered with a passing error (HTTP 408, 409, 429, or 500 and above) is sent again by the app itself; the SDK's own retries are off. A request has `Limits.api_attempts` (10) attempts. The wait before each further attempt is twice the one before, and the waits add up to `Limits.api_wait_s` (300 seconds). Each attempt that follows is logged with its wait and the reason. The user's Stop ends the wait. Any other API error fails the request at once.

1. The working tree is reset to the last tag (the notes of the prompt are written again) and the call is run once more from scratch. The user is not asked twice: the input of the second run carries the Inquiries and the clarifying question of the first run with their answers, as settled, and `ask_user` on a boundary already answered is refused. The history entries read in a run that failed are not counted (§5.4).
2. If it fails again, the prompt is abandoned: the tree is reset to the last tag, nothing is tagged, and the user is told why. The world stays at its date.

A call without tools (Intake, span choice, the Genesis sheet) that fails is run once more; a second failure ends the prompt with the reason, and nothing was written.

A crashed application is not resumed: the guard of the next prompt abandons the unfinished work.

### 8.7 Undo

Undo takes back the last state-changing prompt. It is all code. The user confirms the dialog "This action will erase the previous step progress. Are you sure?".

1. The target is the highest live `P-` tag. If any commit between the previous tag and the tip is not the app's, stop and report. A push that fails also stops Undo with the git error as the notice; the user settles the remote with git and tries again.
2. Tag the tip `rewound/P-NNNN` and, with a remote, push the tag. A tag of this name left by an Undo that was interrupted is moved, so Undo can be repeated.
3. Reset `master` to the previous live tag and, with a remote, force-push with lease. The history file and the read counts go back with everything else. The remote changes of steps 2 and 3 are one atomic push, made before `master` moves: when it fails, the local tags, `master` and the world stay as they were.
4. Remove the messages of the undone prompt and every later message from the Chronicle panel.

Repeated Undo walks back one prompt at a time. Genesis cannot be undone.

### 8.8 Genesis

Genesis runs from the New world screen (§13.2). Nothing is written to disk until the user confirms the world sheet.

1. **Premise.** The user enters the world's name, a description and optionally one map image. The name must not be empty and its world id must not be taken. The premise may name a known world, say that the world copies one, or describe a new imaginary one. The name is only a label: no call is given it.
2. **Questions.** The Chronicler model may ask up to three questions, one at a time, when the description can be read in ways that give different worlds or leaves out what the world cannot be built without.
3. **World sheet.** The model fills the sheet: whether this is a known world, magic level, magic notes, prolog, world notes, Imagined details and calendar (months, days per month, seasons, starting date). Imagined details are for a new world only: short statements of what Genesis invents beyond the user's words, each one line, at most `Limits.imagined_items` (40). They are spread over the seven aspects of a world (§4), so that no aspect the world has is left without one, and each states a thing that holds on the start date, not a plot. The prolog shows the whole world and how it works, not only who rules it. The calendar is the standard one (January to December with their usual lengths, February 28 days, four seasons) unless the user specified another or the known world has its own. The user confirms or denies the sheet.
4. **Changes.** On deny, the user writes "Things to change" and may change the description and the map. The model may ask up to three more questions and fills a new sheet. There is no limit on rounds. A sheet call keeps nothing of the calls before it, so from the first deny on its input holds, in `changes`, every sheet sent back with the "Things to change" written against it (empty when only the description or the map changed), oldest first.
5. **Repository.** On confirm the app creates the repository and writes, in code, `world.yaml` and `world_notes.md` from the sheet, `state.yaml` with the start date, `genesis/`, an empty `history.jsonl`, and a `knowledge/boundaries.md` with no lines. It commits them as the first commit, to which a failed world call is reset.
6. **The world call.** One Chronicler call with tools (§7), given the premise, the questions with their answers, every "Things to change" and the confirmed sheet. It writes:
   - the knowledge base: what is true of the world at its start date in each of the seven aspects (§4), the land first, in particular named things with their causes; the Imagined details among it; and the boundaries of the Unknown. A gap the model can fill sensibly is filled, not made a boundary;
   - `current.md`, dated the start date: how each aspect stands at the start, with its starting figures, which agree with each other;
   - **for a known world only, history entries**: what is known of that world's past up to the start date, the most consequential first and from every aspect, at most `Limits.genesis_history` (300). In a new world `history_add` is refused: its past is established later, by Explore and by time.

   For a known world it writes what it knows of that world at the start date, in every aspect and not only its rulers and wars, and invents nothing; a copy differs only where the user says. For a new world it fills in everything a whole world has that the user's words and the sheet leave unsaid. Before it answers it checks that every aspect is written. Its final message is `{headline}`.
7. **Checks.** The app lints everything written, as after a step, with the same revisions. A world call that fails is run once more; a second failure stops Genesis, deletes the new repository and returns the user to the confirmed sheet with the error.
8. **End.** The app writes chronicle entry 0 from the sheet's prolog, commits, tags `P-0001` and, with a remote, pushes. The World screen opens; its first message is the Genesis message, whose response is the prolog. When writing, committing or tagging fails, the new repository is deleted and the user is returned to the confirmed sheet with the error; a Genesis stopped before the tag leaves no repository either. When only the push fails, the world is kept and the user is shown a warning that gives the git error and asks them to push with git before the next action.

---

## 9. Register and narration

**Register.** The user sets a slider from Realistic (0) to Mythic (100), in steps of `Limits.register_step` (10); the default is 50. It is the user's setting, not the world's: it is kept in the user's preferences (§13.1), can be changed at any time and applies to the calls that start after the change. No world stores it.

The app puts the number into the input of every step, Explore and Genesis call, and the prompts explain the scale:

- **Realistic:** the world behaves as a sober historian would expect. Causes are material and gradual, chance is ordinary, people are of human size, and the telling is plain and exact.
- **Mythic:** the world behaves as its legends would have it. Fate, omens and towering figures shape events, turns are sudden and grand, and the telling is elevated.
- A value between mixes the two in proportion.

The register steers both what happens and how it is told. It never overrides `world.yaml`: in a world without magic a Mythic register makes events grand, not supernatural.

**Narrative.** The Chronicler writes one narrative per step.

- **Spine:** what drove the step, the most weighty first, plus what it means for the matters still open. The weightiest matter may come from any aspect (§4).
- **One world:** the aspects are joined along their causes into one story, never listed one by one.
- **Margins:** about a quarter of the text gives the world its life: the season in the fields, the markets, customs, a minor event far from the centre. They come from the aspects the spine does not reach.
- **Narrator rule:** wording and order are free. Every name, number and cause in the narrative is recorded in one of the three stores when the step ends; a margin that names a thing is a fact and is recorded.
- **Coloring:** light, sound, weather in season, gesture and the mood of a crowd need no record if they assert no name, number, cause or motive and nothing a later step could contradict.
- **Scale:** a week is told in days, places and people; a century in eras, reigns and what lasted. A quiet step says what stayed the same and how people lived through it. Length follows the weight of the period.
- **Voice:** the narrative continues the story without retelling the last entries, in the world's own terms, with no file names, ids or mention of the system. It settles no boundary and hints at none.
- The narrative never suggests the user's next action.

---

## 10. Lint

Run by the app on the working tree after a step, an Explore and the Genesis world call. All of it is code.

- `world.yaml`, `world_notes.md`, `state.yaml`, `history_reads.yaml`, `genesis/` and `chronicle/` are unchanged by the model (its tools cannot reach them; the lint is the second guard).
- Knowledge base: names, the two first lines of each file, the caps, `boundaries.md` exists and its lines have the right form (§5.2).
- `current.md`: header and date (the last day of the period after a step; unchanged after an Explore; the start date at Genesis), the Ongoing section, the cap (§5.3).
- `history.jsonl`: only whole valid lines added at the end; ids in order; labels, dates and caps valid; `to` not after the current date; `replaces` names an existing entry (§5.4).
- Every file is UTF-8, uses `\n` and ends with a newline.
- Nothing else is new or changed in the tree: any other path fails, and so does a file that a link leads away from its place in the world.

---

## 11. Limits

| Item | Value |
|---|---|
| Step span | 1 day to 1,000,000 years; never zero |
| Knowledge base | 40 files; 20,000 characters a file; 200,000 in all; description line 200 characters |
| Boundaries | 15 |
| Current events | 40,000 characters; 20 ongoing lines of 200 characters; 7 shown |
| History entry | Summary 150 characters; description 1000; 8 labels of 40 characters |
| History handed to a call | 40 rows; entries of the last 3 prompts count as recent; 300 labels shown |
| `history_find` / `history_read` / `history_add` | 50 rows / 20 ids / 50 entries per call |
| Genesis history, known world | 300 entries |
| Files per `read_files` / `write_files` call | 40 |
| Model turns per call | 50 |
| Answer cut off at the token limit | 2 repeats, then the call fails |
| Answer corrections / lint revisions | 2 / 3 |
| Retry of a failed call | 1 |
| Attempts of one API request | 10; the waits between them double and add up to 300 seconds |
| Headline / narrative / Explore reply | 140 characters / 1500 words / 800 words |
| Inquiries per step | 2 |
| Choice block | Brief of 3 sentences; 3 generated options of 200 characters |
| Explore | 1 clarifying question |
| Genesis | 1 image; 3 questions before the first sheet and 3 after each denial; 40 Imagined details |
| World notes | 30 notes, 200 characters each |
| Chronicle entries given to a call | 2 |
| Register | 0 to 100 in steps of 10; default 50 |

`PROMPT_CACHE_TTL` (one hour) is a constant of the configuration beside `Limits`.

---

## 12. Division of work

Model calls. This list is closed: anything not on it is code.

| Call | Tools | Prompt file | Default model |
|---|---|---|---|
| Step | Yes | `Chronicler-step-prompt.md` | Claude Sonnet 5.5 |
| Explore | Yes | `Chronicler-explore-prompt.md` | Claude Sonnet 5.5 |
| Genesis questions and world sheet | No | `Chronicler-genesis-sheet-prompt.md` | Claude Sonnet 5.5 |
| Genesis world call | Yes | `Chronicler-genesis-world-prompt.md` | Claude Sonnet 5.5 |
| Intake of an Intervene text | No | `Chronicler-intake-prompt.md` | Claude Haiku 5.5 |
| Span choice | No | `Chronicler-span-prompt.md` | Claude Haiku 5.5 |

`prompts/` holds these six files and the two units files, and nothing else. Every prompt of an earlier design is deleted: the prompts of the domain agents and of Continuity, the Genesis prompts for single domains, and the Chronicler prompts for digests, follow-ups, Inquiry and confirmation blocks and the Explore route. The tone guideline files are deleted too. Every prompt file is checked when the application starts, and a missing one stops it.

The model and the reasoning effort of each call kind are configuration. Requests are streamed. Every final answer is JSON checked against a schema that is also sent as the required output format.

Done by code: checking spans; writing `world.yaml`, `state.yaml` and `world_notes.md`; date arithmetic; the lock and the guard; every git operation; the tools and what they allow; history ids, the `recorded` and `prompt` fields, searching and the read counts; choosing the history rows and labels handed to a call; the lint; the chronicle entry file; the limits; commit subjects; tags; Undo; failure handling.

---

## 13. The desktop application

The screens of the existing PySide6 application stay: the start menu, Load world, the New world screens, the World screen with the Chronicle panel, the main area, the status line and the Next actions block, choice blocks, the Debug view and the menu. This section states them in full so that it can be read alone, and marks what is new with **(changed)**.

### 13.1 General

- Every text is in Verdana, falling back to the system sans-serif. The window opens at 1200 × 800 pixels.
- One world is open at a time. Model calls and git work run on a background thread; the window receives progress as it happens.
- An API credential is read from the environment. Without one, the start menu says so and New world and Load world are disabled.
- The application writes one rotating log file per world, `logs/<world>/chronicler.log`, and its own log while no world is open. A log holds a short line for each step of the user's work, every failure with its traceback, every failed git command, every refused tool call, and for each model call a line (what it was, seconds, tokens, why it failed) followed by the tools it used with their counts and the files it wrote. **(changed)** For a call with tools it also lists the history entries read by id and the number of entries added. It never holds a prompt or a model answer.
- The user's measuring system, `SI` (default) or `US`, and **(changed)** the register (§9) are kept in `~/.chronicler/preferences.json`. The tone setting is gone.
- Closing the window while work runs asks "The Chronicler is still working. Closing abandons the current action. Close anyway?".

### 13.2 Start menu and Genesis

**Start menu:** New world / Load world / Exit, and the path of the log file.

**Load world:** one row per world: name, current date and last change. A world locked by another process, or whose guard fails, shows the reason and stays in the list. The lock is checked when the list is made; the guard (§8.1) runs when a world is opened, and its reason is then shown in the world's row.

**New world:**

1. Fields: World name, Description, Map. Buttons: Submit and Back.
2. A question from the Chronicler model is shown with an answer field and Send. At most three, one at a time.
3. The world sheet shows, read-only: name, **(changed)** "Known world: yes/no", magic level, magic notes, prolog, world notes, Imagined details, calendar. Buttons: Confirm and Deny.
4. Deny shows "Things to change", the description and a Map button, with Send.
5. Confirm shows the waiting texts of Genesis (§13.3) while the world is written and checked, then opens the World screen. If it fails, the sheet comes back with the reason.
6. Back is offered on every Genesis screen before Confirm.

### 13.3 World screen

**Left panel: the Chronicle.** The list of messages, newest at the bottom. Selecting a row shows that message and its response in the main area.

**Main area for the last message.**

- The user's message, then the response so far.
- While an Observe or Intervene action runs, a header above the response: "Choosing time span duration" until the span is known, then "Generating the chronicle for next <span>".
- **(changed)** While work runs, the waiting text follows what the Chronicler is doing. It changes when a call starts and each time the model uses a tool:

| What is running | Waiting text |
|---|---|
| Intake of an Intervene text | The Chronicler weighs your words... |
| Span choice | The Chronicler measures the time ahead... |
| A step, while the model thinks or reads its files | The Chronicler watches the world turn... |
| `history_find`, `history_read` | The Chronicler consults the histories... |
| `history_add` | The Chronicler commits the past to the histories... |
| A write to the knowledge base | The Chronicler revises what is known of the world... |
| A write to `current.md` | The Chronicler records the present... |
| After an Inquiry is answered, until the next tool | The Chronicler weighs your answer... |
| The final answer of a step is being checked and saved | The Chronicler sets down the chronicle... |
| Explore, while the model thinks or reads its files | The Chronicler ponders over your question... |
| Undo | The time turns back... |
| Anything else | The Chronicler thinks... |

  During Explore the history and writing texts of the table apply as in a step.

  Genesis: "Imagining the world..." for the questions and the sheet; "The world is being created" while the app writes its files and the world call thinks; "Writing what is known of the world..." during a write to the knowledge base; "Writing the present day..." during a write to `current.md`; "Writing the history of the world..." during `history_add`; "Adding finishing touches to the world" during a lint revision.

- The status line: `<World name> Year <Y>`, then `Month <M>` and `Day <D>` when the last span had them. **(changed)** Under it, "Ongoing events:" and the first 7 lines of the Ongoing section of `current.md`, each as `<subject>: <what>`.
- When no work runs: the Next actions block. **(changed)** While an Inquiry block waits, only the block is shown.

**Next actions block.** A title "Next actions" over four buttons in one row: Observe, Intervene, Explore, Undo.

- **Observe** shows "Choose time span" with fields for years, months and days, and Proceed and Back. While the years field has not been clicked, Proceed reads "Let the Chronicler decide".
- **Intervene** shows "Describe the intervention" and a field, then the span as for Observe.
- **Explore** shows a field with Proceed and Back. A clarifying question appears in the response with an answer field and Send. The reply ends with the list of newly established details, if any.
- **Undo** shows its dialog. It is disabled when the only live prompt is Genesis.

### 13.4 Messages and the message log

A message is one user action and everything it led to: the user's text, the prompt it created, and its response: notes, the narrative, errors, an Inquiry block with the option chosen, Explore's question and reply, and its state (running, done, failed, abandoned). Messages are kept in `.git/chronicler/messages.jsonl`. No model reads this file. When a world is opened, the first message whose prompt is no longer live is dropped with every later one. Undo removes the undone prompt's message and every later message.

A push that failed leaves the message done, with the warning after the response. An action that ends with any other error leaves its message failed with that error; the guard of the next prompt clears what it left in the tree.

### 13.5 Choice blocks

A choice block shows a brief and four radio buttons, then Proceed: a field for the user's own text, and the three generated options. **(changed)** It is used for the Inquiry only; there is no confirmation of a decree and no decree cap.

### 13.6 Debug view

A Debug button on any selected message that has a response opens a window with a read-only monospace text of every call the message's action made, with the lines of the world log. **(changed)** Per call: kind, start, duration, seconds waiting on the model, tokens, the tools used with their counts, the files written, the history entries read by id, the history entries added, and any lint or validation errors. The Genesis calls are saved in `.git/chronicler/genesis-debug.json`.

### 13.7 Interruptions

Closing the window sets a stop flag that the engine checks between model turns. Work stopped in the middle is abandoned by the guard of the next prompt. **(changed)** No block survives closing: an Inquiry block or an Explore question that was not answered leaves its message marked "Abandoned when the Chronicler was closed." Undo creates no message; it shows a notice such as "Undone: Observe: 23 years. The world is back at 3876-01-01".

### 13.8 Menu

A menu button (☰) on the Genesis screens and the World screen opens an overlay: To main menu, Settings, Exit, Back.

**(changed)** Settings holds two settings: "Metric system", with the choices `US` and `SI`; and a slider with "Realistic" at its left end and "Mythic" at its right (§9). A choice is kept at once and applies to the model calls that start after it.

---

## 14. Runtime requirements

- One computer. One application process per world, enforced by a lock file.
- Python with the official `anthropic` package, PySide6 and git.
- An Anthropic API credential available to the application.
- Optionally one remote per world repository, with credentials that work without a prompt.
- The application's own configuration (worlds home, models, efforts, limits, remote name) lives in a file beside the application, not in any world. The file is `chronicler.toml` in the application folder (the parent of `src/`); `CHRONICLER_CONFIG` overrides the path.
