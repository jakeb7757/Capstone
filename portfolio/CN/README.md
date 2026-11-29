# Assessing My Competency in Networking and Cybersecurity

## Overall Assessment

Through my coursework in Networking and Cybersecurity, I developed an understanding of how networks are structured, how internal and external reconnaissance expose misconfigurations, how security risks are assessed, and how organizations plan for incidents. CIDM 6340 focused on network management, Nmap discovery, Nessus vulnerability scanning, Wireshark packet analysis, and security auditing, while CIDM 6341 expanded into asset inventories, external port scanning with Shields Up, risk assessment frameworks, and contingency planning.

## Areas of Strength

### Network Design and Discovery

One of my stronger areas is understanding how devices and services fit together on a network and using discovery tools such as Nmap to map hosts, open ports, operating systems, and services ([Nmap Assignment](work/NMAP_assignment.docx.pdf), [Managing My Network](work/Managing_My_Network.pdf)).

### Security Auditing and Planning

I also feel comfortable evaluating security controls against organizational needs and writing structured security audits and contingency plans ([CIDM 6340 Security Audit](work/6340_Audit.pdf), [CIDM 6341 Security Audit](work/6341_Audit.pdf), [Contingency Plan](work/Contingency%20Plan.pdf)). These projects helped me see cybersecurity as risk management and operational continuity rather than just blocking attacks.

## Areas for Development

### Vulnerability Scanning and Packet Analysis

Although I gained guided experience with Nessus Essentials ([Shields Up and Nessus](work/Shields%20Up%20and%20Nessus.pdf)) and Wireshark ([Wireshark Write-Up](work/wireshark_writeup.docx.pdf)), I have not used either tool regularly since CIDM 6340. Before performing a detailed credentialed vulnerability scan or deep packet trace independently, I would review tool documentation and current hardening benchmarks.

### Risk Assessment Frameworks

Similarly, while I completed [Personal Risk Assessment](work/Risk%20Assessment%20Write-Up.pdf) and [Asset Inventory](work/Asset%20Inventory%20Write%20Up.pdf) in CIDM 6341, applying formal frameworks (such as NIST or CIS Controls) outside guided coursework still requires structured reference review.

## Knowledge I Still Need to Develop

Most of my hands-on Networking and Cybersecurity experience comes from small-business audits and home-lab environments. Scaling those practices to multi-user production infrastructure—implementing continuous monitoring, authenticated/credentialed scanning, TLS termination, centralized logging, and ongoing vulnerability remediation—remains an area I plan to grow into, and one directly reflected in GridForecast's one-year architecture projection.

## Evidence of My Networking and Cybersecurity Competencies

- [Nmap Assignment](work/NMAP_assignment.docx.pdf) demonstrates active host discovery, port/service fingerprinting, and attack-surface analysis on a segmented vs. flat network.
- [Managing My Network](work/Managing_My_Network.pdf) demonstrates network design and management for stated requirements.
- [Shields Up and Nessus (Redacted)](work/Shields%20Up%20and%20Nessus.pdf) demonstrates complementary external TrueStealth perimeter testing and internal Nessus vulnerability triage. *(Updated per Evolution 4 feedback to replace the client firm's public IP address with `X.X.X.X`, matching the Nmap report convention.)*
- [Wireshark Write-Up](work/wireshark_writeup.docx.pdf) demonstrates packet capture inspection and protocol analysis.
- [CIDM 6340 Security Audit](work/6340_Audit.pdf) and [CIDM 6341 Security Audit](work/6341_Audit.pdf) demonstrate evaluating technical and administrative security posture for a small business.
- [Personal Risk Assessment](work/Risk%20Assessment%20Write-Up.pdf), [Asset Inventory](work/Asset%20Inventory%20Write%20Up.pdf), and [Contingency Plan](work/Contingency%20Plan.pdf) demonstrate asset classification, risk evaluation, and incident recovery planning.

## Integrating Networking and Cybersecurity with the CISBA Curriculum

A concrete cross-area example comes directly from my own [Nmap Assignment](work/NMAP_assignment.docx.pdf): scanning my workstation revealed a MySQL database server listening on port `3306` and accepting connection attempts from the local network (flagged as `unauthorized`), leading to my recommendation to bind MySQL to `localhost` (`127.0.0.1`) rather than all interfaces (`0.0.0.0`). That single finding links **Networking & Cybersecurity** (port/exposure scanning) directly to **Data Management** (the database service holding stored tables) and **Software Systems** (service configuration).

I carried that exact lesson into **GridForecast**, where CN acts at two levels:

- **Prototype Security & Integrity Controls (Implemented Now):**
  - Loopback-only network binding (`ALLOWED_HOSTS = ["127.0.0.1", "localhost"]` in [settings.py](../../prototype/config/settings.py) and strict `validate_loopback_addrport` checks in [preparation.py](../../prototype/gridforecast/preparation.py)) so the prototype never binds to `0.0.0.0` or exposes SQLite/analytical endpoints on a shared LAN.
  - Required `DJANGO_SECRET_KEY` environment variable (no fallback secret, `.env` gitignored) and read-only `@require_safe` HTTP views that reject invalid GET filters with HTTP `400`.
  - Offline cryptographic verification (`verify_eia_study`, `verify_noaa_study`, and `PreparationState` SHA-256 fingerprinting) that fails closed (`503` / `CommandError`) if frozen inputs or database state diverge.
- **One-Year System Projection (Documented Extension):** Expanding GridForecast from a local reviewer prototype to a multi-user platform adds TLS encryption, role-based authentication, segmented PostgreSQL network access, scheduled credentialed scanning, audit logging, and automated encrypted backups ([Proposal](../../proposal/proposal.md), [README](../../prototype/README.md)).

## Sources Consulted

- **CIDM 6340 — Network Management and Information Security:** Instructor-assigned course readings and **CMMC Level 1 Audit** materials provided by **Dr. Jennex** (West Texas A&M University, <https://www.wtamu.edu/>); Gordon "Fyodor" Lyon, *Nmap Network Scanning & Reference Guide* (<https://nmap.org/book/man.html>); Gerald Combs & Wireshark Foundation, *Wireshark User's Guide* (<https://www.wireshark.org/docs/wsug_html_chunked/>); Tenable, Inc., *Tenable Nessus Documentation* (<https://docs.tenable.com/nessus.htm>); and Steve Gibson (Gibson Research Corporation), *ShieldsUP! Internet Vulnerability Profiling* (<https://www.grc.com/intro.htm>).
- **CIDM 6341 — Cybersecurity Planning and Risk Management:** Instructor-assigned cybersecurity planning and risk-management readings (West Texas A&M University, <https://www.wtamu.edu/>); Piriform / CCleaner, *Recuva Documentation* (<https://www.ccleaner.com/recuva>); Openwall Project (Alexander Peslyak), *John the Ripper Documentation* (<https://www.openwall.com/john/doc/>); and Prey, Inc., *Prey Endpoint Tracking & Anti-Theft Documentation* (<https://help.preyproject.com/>).
- **Security Standards Referenced in Coursework Reports:** Ron Ross et al., *NIST SP 800-171 Rev. 2: Protecting Controlled Unclassified Information in Nonfederal Systems and Organizations* (National Institute of Standards and Technology, <https://csrc.nist.gov/pubs/sp/800/171/r2/upd1/final>); Center for Internet Security, *CIS Critical Security Controls & CIS Benchmarks* (<https://www.cisecurity.org/controls>); and U.S. Department of Defense, *Cybersecurity Maturity Model Certification (CMMC)* (<https://dodcio.defense.gov/CMMC/>).

## Connection to My Prior Experience

Before this program, I used business dashboards and internal tools without visibility into the network architecture or security controls protecting them. Coursework in CIDM 6340 and 6341—combined with securing GridForecast's local runtime and removing sensitive artifacts (`db.sqlite3`, unredacted IP addresses) from public version control—made security hygiene an active part of how I build and publish systems.

## Where I Stand Now (Capstone Update)

Applying CN thinking during the capstone reinforced two practical habits: treating repository hygiene and secret management as continuous checks rather than afterthoughts, and verifying input/database integrity cryptographically before serving analytical outputs. While GridForecast's prototype intentionally keeps multi-user network infrastructure out of scope, its local security boundary (`127.0.0.1`-only serving, non-blank `DJANGO_SECRET_KEY`, strict input allow-lists, and SHA-256 tamper detection) establishes a clean foundation for the full one-year system.

## Courses Represented

- CIDM 6340 — Network Management and Information Security
- CIDM 6341 — Cybersecurity Planning and Risk Management

## AI Use

- **ChatGPT:** Used during Evolution 4 to review alignment with assignment requirements and refine wording and formatting of competency descriptions.
- **Codex (GPT-6) & Antigravity (Gemini 4 Neon & Gemini 4 Carbon):** Assisted with implementing GridForecast's local security checks (`ADR-0014`), SHA-256 integrity verification (`ADR-0059`), regenerating the `X.X.X.X`-redacted copy of `Shields Up and Nessus.pdf`, and revising this appraisal to address Evolution 4 feedback.
