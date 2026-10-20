# Feedback on Evolution 4: Networking and Cybersecurity

File read: `CN/evolution.md`, as committed on 2026-10-11.

## Rubric outcome

| Dimension | Level | Reason |
|---|---|---|
| Completeness and quality | Developing | The appraisal lists no source you consulted and has no new statement of how the four areas fit. |
| Evidence and artifacts | Strong | Nine reports are in `CN/work/`, and the evidence paragraph pairs each one with the claim it supports. |
| Self-assessment accuracy | Proficient | Your weaknesses in Nessus, Wireshark, and risk frameworks are specific, and each gives the reason that you have not used it since the course. |
| Integration thinking | Developing | One paragraph lists what the other areas depend on, in general terms, and no new statement follows. |
| Professional presentation | Strong | The appraisal renders cleanly, reads in your own voice, and is organized by the prompt's parts. |

## What is working

Your evidence paragraph pairs each claim with a report: the Nmap report for network discovery, "Managing My Network" for network design, and the contingency plan for contingency planning. All nine reports are in this repository, so I could open each one from the appraisal.

Your third tier reports a gap beyond the tools. Your coursework taught you to identify risks and write plans, and you have "less experience with continuous monitoring that would take place in a real organization."

## What needs attention

`CN/work/Shields Up and Nessus.pdf` shows the public IP address of your client firm on pages 1 and 3. The same file is in your public `jakeb7757/6340` repository. Replace the file in both places with a copy that hides the address, as your Nmap report does with "X.X.X.X". Git keeps earlier versions, so the old copy stays readable in each repository's history. Anyone can read the history of `jakeb7757/6340`, and making that repository private closes it.

Add your AI-use line to `CN/evolution.md`, because the line is now in `CN/README.md` only. At the final commit, this appraisal moves to `portfolio/CN/README.md`.

Add the new statement that the prompt asks for, one that shows how the four areas fit. Your Systems Development appraisal also has none. Base it on a mechanism from your own work, such as the Nmap example below.

## Integration readiness

Not yet ready. Your Nmap report found a MySQL server on your workstation that accepted connection attempts from the local network, and it recommends binding MySQL to localhost. That is a Data Management component with a network exposure that a Networking and Cybersecurity scan found. The integration section stays at the level of general dependencies and does not use it.

## Question to carry forward

In the prototype, which component will hold the data that needs protection, and which users or services should be able to reach it over the network?
