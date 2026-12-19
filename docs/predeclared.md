# BMEN 642 predeclared rules

Locked December 14, 2026. These rules come from Sections 2, 3 and 5–7 of the approved [final project plan](final_project_plan.md) at commit `429ead7`. The section numbers below match the plan. The December 15 clarification of the single-notice check and correction of the October example were recorded before any check results. Any unavoidable change will be dated and explained in [the decision log](decision_log.md). No rule will be changed in response to results.

## What was known at the time of this declaration

The October 8 Smoky Lake case, the old five-year run and the planning figures in the approved plan had already been seen. The worked examples and planning counts below are prior information. They do not establish how the new reader or routing comparison performs. The new reader's output, all Valhalla travel times and all speed-sweep results were still unseen.

## Order of work

Fix the reader's wording patterns using only the permitted development examples and commit the reader before the final check. Hanna independently completes the blank answer sheet. Commit her answers before running the frozen reader on the 20 checks. Preserve the first comparison. Use UTC for elapsed time and Alberta local time for display. Match closure records exactly and use a tolerance of 0.001 minute for travel-time tests.

## 2. Conceptual model (report Section 2)

| Element | Decision | Source |
|---|---|---|
| Study year | December 1, 2025 to November 30, 2026, Alberta local time | OK |
| Why this year | Most recent full year; the only one with many virtual-physician notices; pages about 4 days apart, 14 at most | EV |
| Origins | 2021 dissemination areas, census representative point, 2021 population | SC, [1] |
| Municipality | Census subdivision; all 414 with population | SC |
| EDs | The 102 on the AHS emergency list. Always-open is the comparison condition | A4 |
| Roads | Road Network File 2025, Alberta plus 25 km beyond the border; all roads two-way because the file has no one-way information | SC, EV |
| Speeds | TomTom July 2026 median for each road class | OK |
| Time | Event-based: a new interval starts whenever any ED changes state. Durations use elapsed hours in UTC. Alberta advanced its clocks on March 8, 2026 and kept UTC−6 on November 1 | A4, FB |
| Experimental factor | ED availability: continuous or intermittent | A2 |
| Second comparison | Eligibility: on-site physician required (main), or virtual coverage is enough | A4 |

**Responses**

| | Definition | Source |
|---|---|---|
| **R1 (primary)** | Population-weighted municipal mean of added road minutes to the nearest open ED, intermittent minus continuous, for each interval | A4 |
| R1 yearly summary | Average added minutes while affected, weighted by people and hours | EV |
| **R2 (diagnostic)** | Added minutes, ED used and distance for each origin | A4 |
| **R3 (diagnostic)** | Affected hours per resident, and number of separate episodes, for each municipality | A4 |
| Overlap check | Share of affected time when the origin's second-nearest ED is also closed | A2, FB |

- An origin is **affected** when added minutes are 1 or more. Smaller differences are within the noise between routing tools (12.5 seconds on average for Alberta in [1]).
- **Overlap check, in words** (FB A2): if only the nearest ED is closed, "second-nearest ED" gives the same answer as the full network. The full network is needed exactly when both are closed. The check reports how often that happens.
- **Averages** use origins that have both travel times and a population. Every average is reported with its coverage. An origin with no route is a status, never zero (A3, FB).

**Municipalities featured by name.** Results are computed for all 414 and summarized by rurality type (Statistics Canada SAC 1 to 7). These 14 get full results. In each type: the most populous, plus the most populous where at least half the origins are affected and at least half of the affected time survives the Section 3 rule. The Smoky Lake pair is the worked example from A3.

| Type | Most populous | Affected example |
|---|---|---|
| 1 Metropolitan area | Calgary | Redwater |
| 2 Urban centre, tracted | Wood Buffalo | none exist this year |
| 3 Urban centre, not tracted | Okotoks | none exist this year |
| 4 Strong urban influence | Grande Prairie County No. 1 | Beaver County |
| 5 Moderate | Mountain View County | Town of Ponoka |
| 6 Weak | Cold Lake | Yellowhead County |
| 7 None | Saddle Lake 125 | Acadia No. 34 |
| Worked example | Town of Smoky Lake | Smoky Lake County |

This is a purposive set, chosen with planning figures to cover every size and rurality type. It does not estimate how common closures are. *Planning:* 5 of 75 municipalities in types 1 to 3 are affected, and 110 of 339 in types 4 to 7.

**Assumptions to state:** EDs are open when no closure is counted; every ED normally runs 24 hours; residents leave from one point per dissemination area; everyone drives.

## 3. Which closures count

> **A closure counts only if AHS clearly stated when it started and ended, and no replacement notice later gave different times for it. Everything else is left out and counted.** (OK)

### The rule applied

| The notice gives | Result | Source |
|---|---|---|
| Dates and times: "October 8 (5 pm) - October 9 (8 am)" | Counts | OK |
| A repeating rule with times: "each night Monday to Thursday from 8:00pm to 8:00am" | Counts | OK |
| Only open hours (Bow Island) | Counts: closed outside them | OK |
| Times in the date lines or reason line (Barrhead) | Counts | OK |
| Days or dates without times (Consort, Hardisty, "closed overnight") | Left out: `no_clear_hours` | OK |
| "For some disruption times" (Hinton) | Left out: `not_continuous` | OK |
| Refers to another notice (Two Hills, "SU #7136") | The stated times count; the rest is left out: `refers_elsewhere` | OK |
| Diversion, or "closed", with virtual coverage stated | Left out: `conflicting` | OK |
| Diversion without stated coverage | Closed | OK |
| No physician, and no virtual coverage stated | Closed | A4 |
| Virtual coverage stated as fact | Virtual: a closure in the main result, open in the comparison | OK |
| "Virtual coverage may be available" | Not stated coverage, so closed in both | OK |
| Another service only (e.g. internal medicine) | Not an ED closure: `not_ed` | A4 |
| Fewer care spaces, ED still open | Not a closure: `fewer_spaces` | Hand cases |
| Typo with one possible reading | Corrected and logged | OK |
| Typo with more than one reading | Left out: `unclear_typo` | OK |

### Details the code needs

| Question | Decision | Source |
|---|---|---|
| What is a replacement? | The older notice has left the page and a newer one for the same ED gives different times for an overlapping period. The older closure is left out: `replaced` | OK |
| Same times in both notices? | Counted once | A3 |
| Two notices on the page together? | Both count. Overlapping hours are counted once, and closed outranks virtual | OK |
| A notice disappears with no replacement? | Its stated closures still count | OK |
| One block is readable and another is not? | The readable block counts; the other is left out | OK rule |
| When does a repeating rule start? | Its start date, or the day it was first posted if that is later. Earlier nights are left out: `before_posting` | EV (Two Hills, August 2025) |
| When does a repeating rule end? | Its stated end date. If that is "TBD", the last page that shows the notice | Hand cases |
| Is the stated end date itself closed? | No. It is the day service returns | Hand cases |
| A date has no year? | The year that puts it closest to the posting date | Hand cases |
| "12 am" and "2400"? | Start of that date, and end of that date | Hand cases |
| Closure crosses the edge of the study year? | Clipped to the year | A4 |

### Worked example for the report: Smoky Lake

| Period | Posted first | Replaced by | Counted |
|---|---|---|---|
| February 5 to 27, 2026 | Closed without a break, 520 h | Four nights, 64 h | 64 h |
| October 2 to November 2, 2026 | Five closures, 132 elapsed hours as posted on October 2 | Last one cut from 48 h to 3 h | 87 h |

Alberta had [no clock change on November 1, 2026](https://www.alberta.ca/albertas-new-time-system-abt). The five closures as posted on October 2 total 132 hours. The last closure originally ran from October 31 at 8 am to November 2 at 8 am, a span of 48 hours. The replacement reduced it to 3 hours, leaving 87 hours in total. Counting the full span from October 2 at 5 pm to November 2 at 8 am would give 735 hours (FB A2).

### Known cost

The result is an underestimate. *Planning:* 177 of 220 notices give at least one counted closure. About 70% of affected person-hours are kept, against an upper figure that treats every left-out notice as closed for its whole period. The average added trip barely changes (22 against 23 minutes). Consort and Hardisty are about 80% of the missing closed hours, but the gap reaches further than those two.

**"Not assessable" has an exact meaning:** if less than half of a municipality's possible affected person-hours comes from counted closures, its hours and episodes (R3) are marked "not assessable", never "unaffected". Its added minutes (R1) are still reported when at least one closure counts. *Planning:* 37 municipalities with 81,243 people, including the Consort, Hardisty, Rocky Mountain House, Westlock and Barrhead areas. They are listed in the appendix.

## 5. Verification (report Section 4)

**Obligation** (A3 Obligation 1, revised): the reader must turn AHS notices into the closures the notices state, keep separate closures separate, apply replacements, and leave out anything unclear with the right reason.

**Why this one:** every yearly result depends on it, and FB A3 named its gaps: revised notices, overlapping notices, reduced service.

**Development examples.** These are already answered, so no new questions are needed: hand cases H1 to H6, updated to the Section 3 rule, and the examples in Section 3. The reader may be built using only these.

**Final check: 20 notices it has not been built on.** Drawn at random (seed 642) from the 194 notices left after removing the development ones:

`N0f45d680f6` `N6afd5edfb8` `Nacb3221b67` `N30773f4809` `N3103c1fd1a` `Ndb9a971761` `Nc9e88375c1` `N6e433e3a27` `N8afae95a15` `Ncd4f30f878` `Nda675eecc2` `Ndd638544bc` `N20d084638f` `Nc253e4f59c` `Nf10978c958` `N4e7d3dad60` `Nd494a8f300` `Nf276cb927d` `Nfca857e723` `N0f48f7a51c`

1. Hanna answers each notice on its own, **before** seeing any reader output for the 20 notices. The protected sheet (`tests/audit_answers.xlsx`) shows the ED name, first and last page dates and original notice text in fixed row order. Only the three answer columns are editable. The separate `tests/audit_example.xlsx` shows development case H2.
2. Use Alberta local time. Enter one `YYYY-MM-DD HH:MM / YYYY-MM-DD HH:MM` interval per line in `closures` and one matching `closed` or `virtual` label per line in `labels`. List each distinct exclusion code once in `left_out_reasons`, one per line. Leave inapplicable cells blank. Apply the posting rule for recurring schedules. Do not apply replacements or clip to the study year.
3. Check the fixed columns and row order, transfer the completed answers to `tests/audit_answers.csv` and commit the answers before comparison. Run the frozen reader once per notice with only that notice as input and no study-year bounds. Preserve the first comparison.

**Result:** Count a notice as an exact match only when all interval endpoints, their paired labels and the set of left-out reasons agree. The order of the intervals does not affect the score.

**Scope:** The 20 notices do not test replacements or study-year clipping. The Smoky Lake development examples and the planted fault that ignores replacements test the replacement rule. Report that evidence separately from the score out of 20.

| Outcome | Claim |
|---|---|
| 20 of 20 | Conformance supported for reading individual notices with this year's wording. With 20 checks and no errors, an error rate up to about 14% cannot be ruled out (95% confidence) |
| Fewer | The first result is kept and reported. The cause is fixed once, the year is rerun, and the claim is limited to the kinds of notice that matched |

**Supporting checks, in the same activity:**
- *Always true:* every date and time is used or listed; every closure ends after it starts; every notice ends up in at least one of the two tables.
- *Same meaning, same answer:* "8 pm", "2000" and "20:00"; blocks in a different order; an unrelated notice added.
- *Planted faults, each of which must be caught:* replacements ignored; "may be" read as stated coverage; separate closures merged; a notice without times given whole days; unclear text dropped without a record.
- *Second opinion:* differences from the old parser are listed and explained by group.

**Planned, not the headline:** A3 Obligations 2 and 3. Their tests already pass and are cited as support, with their synthetic values justified by the wrong answer each planted fault would give (FB A3).

## 6. Operational validation (report Section 5)

**Response** (A4, V1): added minutes for each origin. **Question:** do modelled added minutes agree well enough with independent routing under the same closures?

**Reference** (A4): Valhalla 3.9.3 with OpenStreetMap extracts for Alberta and Saskatchewan dated December 14, 2026, standard car settings, no live traffic.
- *Independent:* road map, speeds, turn rules and routing method.
- *Shared:* origins, ED locations and closures, so agreement says nothing about those.

**Cases** (FB A4: fix the sample first): **every origin affected during the year** (*planning:* 405), each at the closure situation that affects it for the most hours. No sampling. For each origin, Valhalla gives times to its 15 nearest EDs by straight line, so it can pick a different ED than the model. **Control group:** 100 unaffected origins from the same municipalities (seed 642), reported separately so easy zeros cannot raise the score.

**An origin agrees if** added minutes differ by 5 or less **and** both tools call it affected (A4).

**The model is adequate if** at least 90% of origins agree overall **and** in every group below. Overall agreement cannot make up for a failing group (A4).

| Group | Split | *Planning* counts |
|---|---|---|
| Rurality type | 1 to 3, 4, 5, 6, 7 | 16, 27, 180, 161, 21 |
| Trip to the open ED | under 30, 30 to 60, over 60 min | 154, 227, 24 |
| EDs within 60 min | 2 or fewer, 3 or more | 55, 350 |
| Added minutes | under 10, 10 to 20, over 20 | 79, 100, 226 |
| Share of driving on CLASS 22 | below or above the median | about 202 each |

A group with fewer than 10 origins is described, not judged: one miss would fail it.

**Why 5 minutes and 90%:** FB pointed to [1], which compared road-file and Google Maps times on 7,000 routes and examined differences over 5 minutes. It reports 99% within 5 minutes, but also 389 routes over, which is 5.6%. Added minutes combine the error of two trips, so 90% is set below both figures. Both numbers are declared judgments.

**Largest disagreements:** the 10 largest are inspected and labelled as code, concept, reference or unresolved (Lecture 8).

**Why not V2 or V3** (FB A4): V2 would be better if most added minutes were near zero, and V3 if the main claim were about exposure time.

**Google Maps** (FB suggestion): not run. A4 recorded the limits on keeping its data. Reported as planned work.

**If Valhalla cannot be made to run by Wednesday at noon:** use the public Valhalla server and state that its map date is not controlled. If that fails too, report the attempt and leave the claim unsupported, as the brief allows.

## 7. Uncertainty and sensitivity (report Section 6)

### The three uncertainties (A4), and how they meet in one number (FB)

| | Uncertainty | Treatment | What it changes |
|---|---|---|---|
| U1 | Are the notices complete and correct? | Bound: the Section 3 rule, plus the left-out list | Which closures exist, so mostly hours and episodes |
| U2 | Are the road speeds right? | Examine: the sweep below | Minutes, and which ED is nearest |
| U3 | Does virtual coverage count? | Examine: run both ways | Which EDs are open |

**U1 mechanisms** (FB):

| Mechanism | Example | Mainly affects |
|---|---|---|
| Missing | Smoky Lake absent from the October 23 page while a closure was still planned | Hours, episodes |
| Late or revised | Smoky Lake, February and October | Hours |
| Incomplete | Consort, Two Hills | Place, hours |
| Uneven by region | Left-out notices counted by town and rurality type | Comparisons between places |

**Scenario table** (FB: best and worst case): always open; virtual coverage is enough; main result; every left-out notice treated as closed for its whole named period. The last row only sizes what was left out. It is not a second result, and it is not part of the sweep, because the brief says not to turn missing knowledge into a numeric factor.

### The sweep

- **Target** (A4: two municipalities, same closures, different road dependence): **Town of Smoky Lake and Smoky Lake County.** They face the same ED closures, and CLASS 22 roads carry about 3% and 19% of their driving time. *Planning:* 30.8 and 17.6 added minutes while affected.
- **Response:** each one's average added minutes while affected, and the gap between them. The other affected municipalities go in an appendix from the same runs.
- **Method** (A4): factor mapping, one speed changed at a time, everything else at its median.

| Factor | Normal | Tested | Source of range |
|---|---|---|---|
| CLASS 22, range and township roads | 61.0 km/h | 51, 56, 66, 71 | Middle half of TomTom speeds, 50.9 to 71.1 |
| CLASS 21, rural highways | 104.2 km/h | 94, 99, 107 | Middle half of TomTom speeds, 93.6 to 107.4 |

- **Why CLASS 22 and not CLASS 23:** A4 chose CLASS 23 using Consort range and township roads. Matching showed those roads are CLASS 22 (3,000 of 3,005 km). FB A4 asked for exactly this check.
- **Why CLASS 21 as well:** A4 said the final class depends on its contribution to ED routes. CLASS 21 carries most of the driving time here. Without it, a stable result could just mean a little-used road was varied.
- **Material change** (A4): an affected municipality becomes unaffected or the reverse, or the order of the two changes. Added: either value or the gap moves 5 minutes or more, the same size of difference accepted between routing tools in Section 6.
- **Verdict** (A4): supported if nothing material changes at any value, conditional if it changes at some, unstable if it changes at all.
- **Two sanity runs, not used for the verdict:** CLASS 22 at 80 km/h (the Driver's Guide default), and CLASS 22 closed, which is the 0 km/h check from FB. The second should leave some origins with no route, shown as a status and never as zero.
- **Diagnostics:** ED used, distance, CLASS 21 and 22 share, affected population. A single trip must never get slower when a speed goes up.

### What results would change (FB A4: decide before looking)

| If | Then |
|---|---|
| A validation group fails | The claim excludes that group |
| The sweep is conditional | The claim states the speeds where it holds |
| The sweep is unstable | No claim that one municipality is harder hit |
