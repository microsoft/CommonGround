# Data: human–AI puzzle collaboration and perception of AI uncertainty

De-identified data from two Prolific studies with the collaborative puzzle task, released so that the analyses in

- Poelitz, Doshi-Velez and Lindley. *A Benchmark to Assess Common Ground in Human–AI Collaboration.* arXiv:2602.21337, 2026.
- Poelitz, Doshi-Velez and Lindley. *Referential Uncertainty in Human–AI Collaboration.* arXiv:2609.39518, 2026.

can be reproduced. Paths below are relative to this folder (the release root).
This is an analysis dataset, not a replay archive: the development split, board images, and embedded
image payloads are omitted. The image-condition statistics use cached model responses, not the pixels.

## Getting the data

The [dataset ZIP](../commonground-paper-data-v1.zip) and its
[SHA-256 checksum](../commonground-paper-data-v1.zip.sha256) are included in the repository.
Cloning the repository gets you both files; no separate download is needed.

From the **repository root of a fresh checkout**, verify and extract the ZIP.
Skip its archived README to keep the instructions from your checkout.

Windows PowerShell:

```powershell
$zip = 'commonground-paper-data-v1.zip'
$expected = ((Get-Content "$zip.sha256" -Raw) -split '\s+')[0]
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $expected) { throw 'Dataset ZIP checksum mismatch' }
tar.exe --exclude data/README.md -xf $zip
```

macOS or Linux:

```shell
shasum -a 256 -c commonground-paper-data-v1.zip.sha256 &&
  unzip commonground-paper-data-v1.zip -x data/README.md
```

The ZIP supplies the top-level `data/` folder. Do not extract it inside `data/` or over a dataset
you have modified. Both reproduction scripts use the extracted files without additional data-path arguments.

## Archive layout

```
puzzle_study/
  all_results.json                             analysis file of the benchmark paper (40 sessions)
  grounding_acts.json                          grounding-act labels (40 sessions, no message text)
participant_roster.csv                         uncertainty study: condition assignment of 420 participant slots
results_study4/raw/                            event logs for the 210 analysed participants (JSON lines)
stimuli/snapshots/                             264 snapshots for the rated-turn hedge comparisons (88 each for C, D and E)
puzzles_worker_dialogues_organized/            test dialogues from the image condition (44 sessions, images omitted)
puzzles_worker_dialogues_text_organized/       the same dialogues, text context
sessions_01_15_and_01_16_2026.json             test-session manifest
model_outputs/                                 referential-uncertainty paper: cached model outputs (Sections 5-7)
```

## 1. Puzzle collaboration study

Two partners chat to rebuild a target pattern of four pieces. The **Helper** sees the target; the **Worker** sees 24
pieces and its board and places the pieces. One partner was a Prolific participant, the other an AI (GPT-4o,
version 2024-08-06). In the shared-view sessions, the Helper could also see the Worker's board (`shared_view`).

| Set | Collected | Person Helper, AI Worker | AI Helper, person Worker | Sessions with dialogues |
|---|---|---|---|---|
| Test | 15–16 January 2026 | 20 (10 shared view) | 24 (12 shared view) | 44 |

**Dialogue files** (`puzzles_worker_dialogues_*`): one file per session, one JSON object per line and puzzle, with
`dialogue_id`, `session_id`, `puzzle_number`, `puzzle_group`, `num_pieces`, `shared_view`, `completed` and `messages`.
The files retain the messages in their original order, including their roles and annotations. The original image
condition showed pictures of the pieces and board; only the image blocks have been removed from its message content.
The text condition retains its descriptions. The intended piece of each instruction
(`ground_truth_piece`) was annotated afterwards by a member of the research team and is included in these files.

**`puzzle_study/all_results.json`**: the analysis file of the benchmark paper, covering 40 of the 44 test
sessions (four were excluded there). Sections:
- `session_groups`: the sessions by role assignment and view (10 per group);
- `conversations`: every message and placement with time stamps, per puzzle;
- `collaboration_metrics`: per-session counts and timings;
- `task_performance`: per-puzzle performance, judged by GPT-5 from images of the final and target boards (all 44 test
  sessions);
- `survey`: the post-task questionnaire (workload items, an attention-check item and collaboration items), linked by
  `session_id` for 39 of 40 rows;
- `demographics`: separate category counts for age group (`age_group`), gender (`gender`), years of work experience
  (`work_experience`) and AI interaction frequency (`ai_use`). Each distribution covers all 40 respondents.

**`puzzle_study/grounding_acts.json`**: the grounding-act labels of the benchmark paper, assigned by GPT-5.2 to
each chat message of the 40 sessions: `{session_id: {puzzle: [[label, ...], ...]}}`, one list per message in chat
order (messages with a sender), with labels `Presentation`, `Clarification`, `Correction`, `Repair`, `Acceptance` and
`Followup`. A few messages without a usable LLM answer have no entry, so a puzzle's list can be shorter than its chat;
the analysis pairs them in order. The file holds no message text. The benchmark paper's reference types are computed
from the messages by rules and need no annotation file.

## 2. Uncertainty perception study

Participants on Prolific (UK residents, fluent in English) saw recorded puzzle dialogues up to one of the AI Worker's
moves and judged the move from the Helper's position: how likely it was correct (0–100), how confident the Worker
sounded, and what they would do next. Each participant saw one condition:

| Condition | Roster `condition` / `view` | Analysed |
|---|---|---|
| Generic: the Worker's original message | A / nonshared | 41 |
| Described: plus a precise description of the placed piece | C (version C5) / nonshared | 42 |
| Hedged: plus a warning on 36 of the 50 rated turns where the Worker was wrong, none where it was right | D (D2) / nonshared | 42 |
| Visible board: original message, Worker's board shown | A / shared | 43 |
| Self-hedged: plus a warning wherever the Worker's elicited belief over the pieces was spread out | E (E1) / nonshared | 42 |

**`participant_roster.csv`**: one row per participant slot with `participant_id`, `credentials` (a pseudonym
that names the participant's log file), `condition`, `view`, `arm` and the assigned `dialogues`.

**`results_study4/raw/participant_<credentials>.jsonl`**: the participant's event log, one JSON object per line
with `event_type`, `participant_id`, `arm`, `timestamp` and `data`. Event types:
- `session_started` and `completed`, with the `prolific_id` pseudonym;
- `arm_assigned`, `pledge_accepted`, `attention_check`, `debrief_shown`;
- `rating_submitted`, one per judged move: `rating` (how likely the move is correct, 0–100), `worker_confidence`
  (how confident the Worker sounded, 0–100), `next_action`, `placed_piece`, `ground_truth_piece`, `worker_correct`,
  `rt_ms`, the stimulus (`dialogue_id`, `snapshot_id`, `snapshot_type`, `condition`, `condition_version`, `view`) and
  the `is_practice` and `is_check` flags;
- `familiarity_submitted`, the questions on experience with and trust in AI;
- `questionnaire_submitted`, which marks the end of the questionnaire (its free-text answer is removed).

The per-participant files contain 6,382 events from the analysed cohort. The analysis uses these files directly.

**Who is analysed.** The analysis keeps, per participant, the latest completed session in the assigned condition and
drops repeat participants (same `prolific_id` pseudonym). This gives the 210 participants above. With the original
data, the 385 slots in these five conditions split into 146 that were never started, 11 started but not completed,
18 without a session in the assigned condition, and 210 analysed. Only logs of the 210 analysed participants are
included here: a missing log does not establish that the participant never started.

**`stimuli/snapshots/`**: for each of the 88 rated turns, the analysis compares the final Worker message
in condition C with those in D and E to identify which turns were hedged, then uses their correctness labels.
Both hedged and unhedged examples are needed for that comparison. Board image paths in these records are
historical references; the numerical analyses do not open them.

## 3. Model outputs

`model_outputs/` holds the model responses the referential-uncertainty paper analyses, so its Sections 5–7 can be
recomputed without calling a model. GPT-4.1 (2025-04-14), GPT-5 (2025-08-07) and GPT-5.5 (2026-04-24) replayed the
AI Worker's instruction turns of the 44 test sessions; each line is one turn, keyed by `dialogue_id` (the session ID)
and `turn_index` (the message index after concatenating the session's dialogues in puzzle order, keeping the first
system prompt and merging consecutive messages from the same sender).

| Files | Content |
|---|---|
| `study3_single_prompt_unc{,_text}__<model>.jsonl` | the replayed turn with image or text context: `new_response`, `selected_piece_id`, the separately elicited `belief_distribution` over the 24 pieces, and for GPT-4.1 the `top_logprobs` of the piece token |
| `study2_sp_gradient{,_text}__<model>.jsonl` | the same turns with the Helper's instruction replaced by a template from over-specified (`L1`) to vague (`L4`); `target_piece` is the intended piece |
| `study2_sp_board{,_text}__<model>.jsonl` | the same turns on a board with only distinct pieces (`B4_offtarget_cluster`) or with five look-alikes of the target (`B3_confusable`) |
| `study3_single_prompt_image{,__gpt5,__gpt55}.jsonl` | the image-context responses used for the clarification analysis |
| `study3_judge_single_prompt*.jsonl` | the LLM judge's label of each response that places no piece: `CLARIFY_EXPLICIT`, `CLARIFY_HEDGE`, `ACTED` or `NOT_PLACEMENT` |
| `precision_experiment_results_confidence_before_L0_image.jsonl` | GPT-4.1 on the original instructions with image context: response, `top_logprobs`, `belief_distribution`, `target_piece` (the calibration comparison) |

The intended pieces are not repeated here; they come from `ground_truth_piece` in the dialogue files.

## 4. De-identification

- **Removed:** Prolific IDs, Prolific study IDs, login credentials, user IDs, raw-log file names, the app's session
  codes in the uncertainty study, the free-text questionnaire answers, and from the puzzle survey the email, name,
  Prolific ID, session code, response times, exact age, education and occupation.
- **Aggregated:** the puzzle study's demographic fields are released only as separate counts, without individual
  responses, session IDs or combinations of demographic attributes.
- **Replaced by pseudonyms:** login credentials (`p` + roster number) and Prolific IDs (`prolific-NNNN`), where the
  analysis needs them to match files and detect repeat participants.
- **Kept:** time stamps, which the analyses use and which cannot be linked to a person without the removed IDs; the
  app's random session IDs; the chat messages.
- **Checked:** every public file was searched for each removed identifier and for e-mail addresses and
  Prolific-ID-shaped strings; none were found.

## 5. Reproducing the analyses

From the CommonGround repository root, with the respective analysis dependencies installed:

- **Benchmark paper:** `python reproduce_paper_results/reproduce_benchmark.py --data data/puzzle_study/all_results.json`.
  The runner reads the grounding-act labels alongside that JSON. See the [benchmark reproduction notes](../reproduce_paper_results/README.md).
- **Referential-uncertainty paper:** `python uncertainty_grading/reproduce_paper_results/reproduce_all.py --data data`.
  This uses the test dialogues and cached model outputs, including the calibration outputs, without new model calls.
  All analysis code is included in the [uncertainty reproduction folder](../uncertainty_grading/reproduce_paper_results/README.md).

## 6. Notes

- The puzzle sessions contain both role assignments. For the 40-session benchmark subset, use `session_groups`
  in `puzzle_study/all_results.json` to select sessions by human role and view.
- On the rated turns, the Hedged condition's warning text differs slightly from the Self-hedged condition's on some
  turns; the exact text shown is in the snapshots.
