# Factorio

**Version:** 0.2
**Date:** 24 December 2026
**Previous Version:** 0.1 (24 December 2026) — initial version
**Maintained by:** Alex
**Status:** Draft. The framework is agreed. No scope or plan has been cut from it yet.

### Key Changes v0.1 → v0.2
- The principle is rewritten with the accepted amendments: levers, budgets and measurable goals.
- A purpose with tie-breakers is added above the principle.
- Heuristics, classes and domains are all accepted, so the pinned and working split is gone.

Factorio is the framework for the fleet of tools, skills, agents and periodic healers that
sits around the base suite (`/scope`, `/plan`, `/review`, `/verify`, `/closeout`,
`/promote`). `ARCHITECTURE.md` says what the suite is. This document says where it is
going. Scopes cite it and never replace it.

This repository is public. Keep spend, pricing, security findings, hostnames and customer
names out of this document.

---

# 1. Orienting Principle

## 1.1 Purpose

1.1.1 Factorio exists so that one person can direct a large amount of capable work and still stand behind what reaches production. At the far end of most of that work are clinics, their staff and their patients.

1.1.2 When goals collide, three tie-breakers apply in order. Protect live data and money before speed. Prove before claiming. Spend tokens before spending Alex's attention.

1.1.3 An agent that is unsure stops and says so through the door (9.1). A clear stop that reports what was found is a good outcome. A confident guess is not.

## 1.2 The principle (Alex)

1.2.1 I am directing intelligence greater than my own, so I cannot check its work by redoing it. I direct by goals and judge by evidence.

1.2.2 The scaffolding that lets me do that is the product and stays. The scaffolding that props up the model is a crutch, and each model release should delete some of it.

1.2.3 For every job factorio sets five levers inside three budgets (1.3).

1.2.4 It serves two goals: more proven work in the world per hour of my attention, and reserved room to explore.

1.2.5 My job is direction, taste and the irreversible. Factorio owns the path.

## 1.3 Levers and budgets

1.3.1 Levers are what factorio sets for each job.

| Lever | What it sets |
|---|---|
| Context | What a job sees, and whether it starts fresh |
| Guidance | How much how-to prose it is given |
| Capability | Model and effort |
| Authority | What it may read, change and decide alone; security sits here |
| Evidence | What proof it must produce before its work counts |

1.3.2 Budgets are what it spends: money (tokens and infrastructure), time to production, and Alex's attention. Attention is the scarcest.

## 1.4 How the levers are managed

1.4.1 Measure by lever, change by class. An agent per lever can audit its lane and report. A change is proposed as an edit to one class's row in the routing table (5.1), where every lever is visible together.

1.4.2 One Watch in the factory domain owns those proposals (4.1.2).

1.4.3 Creativity is budgeted. A factory converges by default, so a share of tokens and attention is reserved for Explore work (3.1).

1.4.4 Factorio should get smaller with each model release. A release that needs more scaffolding is a warning sign.

---

# 2. Heuristics

## 2.1 The heuristics

2.1.1 **The toll follows risk.** Every unit of work pays a toll: review rounds, verify, closeout, promotion. Production data, tenant isolation and money pay the full toll. A low-risk unit, such as a healing or deletion PR, reaches production on a lighter one (for example one review and a green suite).

2.1.2 **Contract, engine, guidance.** Each skill splits into three parts. The contract says what must be true at the end and what evidence proves it. The engine is scripts. Guidance is how-to prose for the current model. The contract and engine survive a new model. Guidance is collocated so it can be deleted.

2.1.3 **One set of PRs per scope.** Review and verify at every phase produce too many PRs to babysit. The target is one set of PRs per scope, promoted once.

2.1.4 **Unit count sets the toll.** Time to production is roughly units times toll, not plan length. Prefer fewer, bigger units bounded by finish conditions.

2.1.5 **Code for what is known, a model for what is judged.** Anything with a known procedure becomes a script. Anything babysat twice becomes an engine with one human gate.

2.1.6 **Scripts look, agents act.** A periodic agent is a cheap detector script that runs often, plus an agent that wakes only when the detector fires. This keeps periodic work inside the token budget.

2.1.7 **New context only for independence.** Judging, reframing and auditing get a fresh context, ideally another vendor. Everything else stays in one context, because every handoff loses detail.

2.1.8 **Expensive thinking on small outputs that steer. Cheap work on large outputs that get verified.** This is the rule for model and effort per class (5.1).

2.1.9 **Persistence test.** Something deserves a persistent agent only if its input changes on its own: the outside world, metrics, or Alex's own activity. If the input changes only when code changes, it is a check or a one-off project.

2.1.10 **Plans cannot discover what running code discovers.** Spend planning on what is irreversible and on what done means. Get a thin running slice early.

---

# 3. Classes

## 3.1 The classes

A class says how a skill or agent is run: model, effort, context, toll and schedule.

| Class | Job | Treatment | Today |
|---|---|---|---|
| Contract | Decide what done means, with Alex | Top model, conversation, one page out | `/prd`, `/scope`, plan reviews |
| Explore | Spikes, research, prototypes; the output is knowledge | Disposable, no toll, budget cap; feeds Contract | research workflow |
| Build | Make the change inside a unit | One context, cheaper model, large output | `/plan`, lanes |
| Judge | Independent verdict | Fresh context, other vendor, never the author | `/review`, `/verify`, `/ready-to-clear` |
| Move | Carry code through environments | Script engine, thin skill | `/promote`, driver-merge |
| Operate | Act on live systems: data fixes, reports, tenant configuration | Runbook script, production gate, read-back at the destination | hand-run scripts |
| Watch | Periodic healing and scouting | Detector script wakes an agent; light toll | `/todo-sweep`, `/backlog-verify`, `/repo-cleanup` |
| Brief | Prepare Alex to decide: context, precedent, the difference shown | Top model, small output, judged by his reaction | none |
| Route | Who works on what, and what reaches Alex | Rules and tables, cheapest model | `/concurrency`, herdr |

```
               Alex: direction, taste, the irreversible
                                ^
                                |  one door
                         [Brief] [Route]
                                ^
                                |
  [Explore] --> [Contract] --> [Build] --> [Judge] --> [Move] --> [Operate]
      ^                                                               |
      +---------------------------- [Watch] <-------------------------+

  ======================================================================
  tools: scripts that read data and act on systems (called by every class)
```

## 3.2 Rules

3.2.1 A skill or agent declares one class. A new skill inherits its treatment from the class.

3.2.2 A skill that spans classes is a candidate to split. `/closeout` judges, heals and archives. `/scope` writes the contract and routes. `/plan` builds, routes and tracks. (thesis — needs testing)

3.2.3 Watch covers healing and scouting. Both are a detector that wakes an agent. A healer outputs a fix. A scout outputs a pitch.

3.2.4 Tools sit under every class. No class owns them.

---

# 4. Domains

## 4.1 Domain list

A domain says which tools and documents a skill loads. A class says how it is run. A
security skill can be a Judge or a Watch.

| Domain | Covers |
|---|---|
| Product code | Services and front ends |
| Infrastructure and CI | Cloud, pipelines, deploys |
| Implementation | Tenant onboarding, go-lives, tenant configuration |
| Data and compliance | Migrations, masking, finance feeds, health-system integrations |
| Security | Access, isolation, testing ideas |
| Business tie-back | Backlog, sales and support signal |
| The factory itself | Skills, routing, run ledger; proposes guidance deletions |

4.1.1 Classes are domain-free, so the same shape extends beyond development. Each domain gets its own Watch and Brief feeding one door (9.1).

4.1.2 The factory-domain Watch is what makes guidance delete itself. It reads the run ledger and proposes guidance deletions and routing changes, proven on replay fixtures (6.1).

4.1.3 Work beyond development (other businesses, a personal overseer) is outside factorio and meets it only at the door (9.2.3).

---

# 5. Routing and Model Mobility

## 5.1 The routing table

5.1.1 One file maps each class to its levers. Skills read it. Model and effort are not set by hand in each skill.

5.1.2 Starting values (thesis — needs testing against the run ledger):

| Class | Capability | Context |
|---|---|---|
| Contract | Top model, high effort | With Alex |
| Explore | Top model inside a budget cap | Fresh |
| Build | Mid model | One context per unit |
| Judge | Top model on the first pass, other vendor | Fresh, never the author |
| Move | Cheapest; the script does the work | Not applicable |
| Operate | Cheapest; the script does the work | Not applicable |
| Watch | Detector script; mid model on wake | Fresh |
| Brief | Top model | The working agent's own context |
| Route | Cheapest; rules and tables | Not applicable |

## 5.2 When a new model lands

5.2.1 Change the rows, not the skills.

5.2.2 Replay each class's fixtures and compare outcomes.

5.2.3 Delete guidance and replay again. Keep the deletion when the contract is still met.

5.2.4 The previous top model becomes the default for more classes. Per class, choose whether the gain is taken as quality or as saving.

---

# 6. Tools That Must Be in Place

## 6.1 The list

| # | Tool | What it buys | Today |
|---|---|---|---|
| 1 | Routing table (5.1) | A new model is a one-file change | Missing; effort is set by hand in three skills |
| 2 | Replay fixtures per skill | A model, effort or prompt change is judged by outcome | `/verify --demo` only |
| 3 | Run ledger: per unit, model, tokens, rounds, days, asks | Shows where time goes; calibrates routing | Pieces |
| 4 | Risk classifier: paths touched give the tier | Sets the toll without asking Alex | A manual lean or full switch |
| 5 | Health detectors | Define healthy for each thing a healer heals | Pieces |
| 6 | Trusted test suite | Proof for every healing and deletion PR | Close, unfinished |
| 7 | Per-scope running copy with a masked data seed | Verification without promotion (7.3) | Stacks run locally without data |
| 8 | One door: queue plus precedent (9.1) | Everything reaches Alex one way | Experiment (scope 10), to be replaced |
| 9 | Promotion engine | Removes babysitting | `/promote`, installed |

---

# 7. Direction for the Base Suite

## 7.1 Position

7.1.1 Build on top of the base suite, after two changes that every new agent inherits: the risk-tiered toll with bigger units (2.1.1, 7.3), and the contract, engine and guidance split with the routing table (2.1.2, 5.1).

7.1.2 Measured on 24 December 2026: the five base skills hold about 3,600 lines of instructions, mostly procedure. Recent scopes produce 3 to 11 plan files each, and each plan file is a gated unit.

## 7.2 `/scope` becomes the contract

7.2.1 Keep the conversation where Alex's view evolves, his decisions, non-goals, finish conditions, a complexity budget and unit boundaries. The output is about a page.

7.2.2 Drop step-level phases, task lists, per-phase plan stubs and the skill checklist. The executing model plans its own path, as scratch.

7.2.3 Phases still buy two things: parallel lanes and cold resume. Keep a boundary only where lanes are truly independent.

## 7.3 Verification separated from promotion

7.3.1 Verification needs a running copy. Promotion needs the shared environments. Today they are the same thing, which is why each phase becomes PRs to babysit.

7.3.2 Tag finish conditions by what they need. Rows provable without an environment gate the phase. Rows that need running code collect into one verify at the end of the scope.

7.3.3 A per-scope running copy lets verify run before any merge. A tunnel to the shared dev database works for scopes without migrations. A masked seed is what isolates the copy.

## 7.4 Review rounds

7.4.1 More effort on the reviewer likely finds more per round, not fewer rounds. (thesis — needs testing against the review ledgers)

7.4.2 Put the strongest model on the first review and on the fix author. Confine later rounds to the fix diff.

7.4.3 When findings concentrate in one component across rounds, raise one question: delete or redesign this component? Give the reframer less context (goal, finish conditions, findings grouped by component), ideally from another vendor.

7.4.4 Put a line and file budget per unit in the finish conditions, so the verify gate checks complexity.

---

# 8. Standing Agent Candidates

## 8.1 Charter

8.1.1 Every standing agent fills the same fields: objective, the input that changes on its own, metric, budget, cadence, authority, output format and retirement rule. An agent that cannot name its input or metric is not an agent (2.1.9).

8.1.2 A pitch arrives as a measured branch or prototype where that is cheap, and as the difference against what is approved (9.1.3). All scouts feed one ranked list with a weekly cap.

## 8.2 Candidates (none committed)

| Candidate | Class | Note |
|---|---|---|
| Outside-world digest | Watch | Releases first; practices filtered by whether they would overturn a ruling |
| Deletion and simplification | Watch | Needs runtime usage; proof is a green suite; the only role that subtracts |
| Security ideas | Watch | Starts from known items; proves ideas on synthetic staging |
| Repeated-activity miner | Watch, factory domain | Starts with the hand-run script folder; also mines repeated rulings |
| Performance | Watch | Needs a telemetry metric |
| CI value for spend | Watch | Rationalize tests; measure before deleting unit tests; keep linters |
| Support signal | Watch | Tickets by clinic and topic after a go-live |
| Business tie-back | Brief, Route | The ranking rule for the door |
| Agent topology | none | Not recommended; routing by measurement (6.1 row 3) replaces it |

## 8.3 Projects, not agents

8.3.1 The test suite, data masking and the documentation-healing fix are scopes with an end. The test suite comes first, because it is the proof other agents depend on.

8.3.2 Comment removal is one sweep, then a lint rule. The standing instruction that adds a comment block at the top of new code has to be settled first.

---

# 9. The Door and the Surfaces

## 9.1 Gatekeeper

9.1.1 The default is to match what is already approved unless there is a reason to revisit it: data, performance, access or other information (Alex).

9.1.2 Precedent lookup comes before any question. Many trivial questions are ones already ruled on that the agent could not find.

9.1.3 A reversible choice with no precedent is decided by the agent and logged as a new precedent. An irreversible choice, or evidence against a ruling, goes to Alex as the difference against what is approved, in the cheapest adequate medium: a prototype for front-end work, a diagram, table or numbers for the rest.

9.1.4 "Do not ask me this again" is a standard answer and creates a precedent.

9.1.5 The gatekeeper is a step the working agent runs. A separate gatekeeper agent adds a handoff.

9.1.6 Open question: the substrate for the door. Candidate: a private repository with one issue per decision, where closed issues are the precedent index.

## 9.2 Surfaces

9.2.1 The work cockpit moves from the terminal multiplexer view to the herdr app (Alex, 24 Dec 2026).

9.2.2 Periodic agents move to Claude Code Desktop's routines or Projects. (exploring)

9.2.3 A personal overseer from another vendor reads only the door, never repositories or production. Factorio stays isolated. (exploring)

---

# 10. Pins and Open Questions

## 10.1 Pinned

| Date | Pin |
|---|---|
| 24 Dec 2026 | The name is factorio; this document is its central place |
| 24 Dec 2026 | The principle, levers and budgets (1.2 to 1.4) |
| 24 Dec 2026 | The heuristics (2.1) |
| 24 Dec 2026 | Nine classes by role in the loop, with domain as a tag (3.1) |
| 24 Dec 2026 | The domains, implementation included (4.1) |
| 24 Dec 2026 | Build on the base suite after two changes (7.1) |
| 24 Dec 2026 | The work cockpit moves to the herdr app (9.2.1) |

## 10.2 Open questions

10.2.1 Open question: the purpose and tie-breakers in 1.1 are a first draft for Alex to edit.

10.2.2 Open question: the substrate for the door (9.1.6), and whether the business backlog tool's decision record is a candidate.

10.2.3 Open question: the first trial for Projects. The test suite is Alex's candidate; the outside-world digest is the cheaper one.

10.2.4 Open question: what a personal overseer can connect to, which decides how the door is exposed.

---

# Edit Log

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.1 | 24 Dec 2026 | Alex, with Claude | Initial version: orienting principle, heuristics, classes and domains, routing, tools list, base-suite direction, candidates, pins and open questions. |
| 0.2 | 24 Dec 2026 | Alex, with Claude | Principle rewritten with levers, budgets and measurable goals; purpose and tie-breakers added; heuristics, classes and domains accepted. |
