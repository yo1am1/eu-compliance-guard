# A look at the output

Every image is real output for FitBox, a fictional project. The Claude Code capture was made by
hand and dates from version 1.1. `make readme-images` generates all the others from the current
version.

**In Claude Code.** The band above the prompt names the next step and shows progress; the
side panel lists the top steps, the questions for the owner and open items by area.

![The band and the side panel in Claude Code](images/band-panel.webp)

**Review progress, never a score.** Separate meters count recorded review steps, points out
of 10, with no total and nothing coloured as a pass.

![The report's review progress for the fictional project: separate meters and the next step](images/report.webp)

**The law beside each requirement.** Each requirement lists the articles a local search
ranks highest, with the words that matched. A suggestion, not a mapping.

![Requirements with the articles to read under each one](images/articles.webp)

**The code behind a fact.** `ground` ranks the code lines that could back an assumed fact,
and names touchpoints and data flows no fact covers.

![ground: candidate code lines for a fact, uncovered touchpoints and a data flow](images/terminal-ground.webp)

**A pull request, screened.** A line that posts a user's email and weight to an outside
address is flagged as personal data, special-category data and a third party.

![pr-check --strict on a diff that sends an email address and body weight to an outside URL](images/terminal-pr-check.webp)

**Where the data flows.** The project graph is parsed, never run.

![The project graph of the fictional project, with one data flow from special-category data to a model call](images/graph.webp)

**An agent's citations, checked.** A cited article must exist in the retained text and a
quotation must be verbatim; an act the tool does not know is "not checked", never "ok".

![cite-check: a correct citation and quotation, an article that does not exist, and an unrecognised act](images/terminal-cite-check.webp)

**A rewritten report is detected.** A run's own checksums cannot catch a report that is
rewritten together with them. The sealed log can.

![seal, then a report edited to say COMPLIANT, then seal --check reporting the run changed](images/terminal-seal.webp)

**Dates, quoted from the text.**

![timeline: application and transposition dates quoted from the GDPR and the ePrivacy Directive](images/terminal-timeline.webp)

**One page for where the review stands.**

![The dashboard: meters, to-do and coverage for the fictional project](images/dashboard.webp)
