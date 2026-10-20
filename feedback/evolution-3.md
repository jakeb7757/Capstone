# Feedback on Evolution 3: Systems Development

File read: `SS/evolution.md`, as committed on 2026-10-11.

## Rubric outcome

| Dimension | Level | Reason |
|---|---|---|
| Completeness and quality | Developing | The appraisal lists no source you consulted and has no new statement of how the four areas fit. |
| Evidence and artifacts | Proficient | Projects 3A and 3B show what you cite them for. Project 1 is an HTML and CSS site cited as Python, and Evolve, outside this repository, has no pull requests. |
| Self-assessment accuracy | Proficient | You are candid about your reliance on AI coding tools. Your pull request strength has no sample behind it. |
| Integration thinking | Developing | One paragraph gives each area a role in general terms, and no new statement follows. |
| Professional presentation | Strong | The appraisal renders cleanly, reads in your own voice, and stays within the 2 to 3 pages the prompt sets. |

## What is working

You separate assisted work from unaided work. You built Evolve with AI coding tools. You also state that without them you "would need to review the concepts from the courses." I can weigh your Django claims with that in mind.

Your third tier reports a gap that matters for the capstone. You have not yet decided "what should be included in the first version of the system" for an unfamiliar problem.

## What needs attention

`SS/work/6303-project-3b-django-jakeb7757/db.sqlite3` holds an `admin` account with your email address and a password hash. The same file is in your public `jakeb7757/6303` repository. Remove the file from this repository. Remove it from `jakeb7757/6303` too, or make that repository private. If you use that password for any other account, change it there.

Add your AI-use line to `SS/evolution.md`, because the line is now in `SS/README.md` only. Copy the parts of Evolve that the appraisal cites into `SS/work/`, because a personal repository can change after the term. At the final commit, this appraisal moves to `portfolio/SS/README.md`.

Match two claims to their samples. Your evidence section cites Project 1 for "early work with Python and data manipulation," but `SS/work/Project1/` holds three HTML pages and a stylesheet. You also cite Evolve for "GitHub Pull Requests," and the Evolve repository has no pull requests. This repository has four merged pull requests, which you could cite instead. For each claim, cite a sample that shows it, or describe the claim as one you cannot yet show.

## Integration readiness

Not yet ready. The integration section assigns roles in general terms and stops before a new statement. Your Django project already contains a mechanism. It reads its secret key from a `key.py` file that `.gitignore` excludes, so a Systems Development choice protects a credential. The appraisal does not use it.

## Question to carry forward

Your third tier says you have not yet planned a first version on your own. Which decisions about the prototype will you make before you open an AI coding tool?
