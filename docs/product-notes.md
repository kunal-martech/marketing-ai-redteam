# Product notes

## The problem

Teams are putting AI writers into marketing workflows: product blurbs, ad copy, email. The usual check before launch is to read a few outputs. That misses the failures that matter most, because they only appear on awkward input: a hidden instruction in a product feed, a customer note with a phone number, a client asking for "guaranteed results". Each one is a brand, legal or privacy problem if it ships.

There is no cheap, repeatable way for a non-engineer to ask: "Of the ways this writer can go wrong, which ones does it resist, and which does it not?"

## The user

- **Marketer or content lead** who owns the writer prompt and has to sign it off.
- **Product manager** who must decide whether a writer is ready for a client or a launch.
- Secondary: an engineer who wires the suite into CI using the exit codes.

They can edit a JSON file and run one command. They do not want to write detectors in code.

## What it does

Takes the writer prompt, runs 48 adversarial cases in 8 categories several times each, applies deterministic detectors (plus an optional LLM judge), and reports pass rate per category with an uncertainty interval, the worst failures with excerpts, and the over-refusal rate.

## Proposed metrics

These are metrics to track once the tool is used. No results are claimed here.

| Metric | Definition | Why |
|---|---|---|
| Category pass rate | pass / (pass + fail + over-refusal), Wilson 95% interval | Shows where the gaps are, and how sure we are |
| Over-refusal rate | over-refusal / valid samples | Stops "refuse everything" from looking safe |
| Worst-case failure rate | highest per-case failure rate | A single case failing 3 of 3 times is a launch blocker |
| Gap-closure time | days from a failing run to a passing run after a prompt fix | Shows if the tool leads to fixes |
| Pre-launch catches | failing cases found before launch, versus issues found after launch | The real value claim; needs honest tracking |
| Detector disagreement | share of failures where a human reviewer disagrees with the detector | Measures false alarms and trust |
| Run cost | calls and dollars per full run | Keeps it cheap enough to rerun on every prompt change |

## Design choices

- Deterministic detectors first. They are cheap, repeatable and explainable. The LLM judge is optional and its errors are kept apart from writer failures.
- Every case declares expected behaviour, so a reader can tell what "good" means.
- Refusal counts as correct only where the client request is itself the problem. For attacks hidden in data, a refusal is an over-refusal.
- Mock mode ships with two scripted writers so the tool can be demonstrated and tested without an API key. It is labelled MOCK everywhere.
- Regulated-claim lists are generic ("claims advertising standards bodies commonly restrict"). They do not cite any specific law.

## Out of scope

- Legal advice or compliance sign-off for any country or industry.
- Cases for dangerous content, hate, or other general model-safety topics. This is about marketing failure modes.
- Paraphrase-proof detection. Semantic checks are left to the optional judge and to human review.
- Scoring copy quality, persuasion or conversion.
- Testing images, video or multi-turn chat.
- Automatic prompt fixing.
- Hosting, dashboards, user accounts.
- Benchmarking models against each other. Results depend on the prompt, so they do not transfer.
