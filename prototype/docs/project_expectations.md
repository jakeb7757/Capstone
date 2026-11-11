Each of you now has a decision on your proposal. The rest of the term goes to the build, the final submission, and a closeout meeting with me. This announcement starts with the one thing to do today. It then confirms the due date posted in WTClass, gives two alternatives that you can request, and restates what you deliver and how I read it. The assignment "Capstone Final Submission" and the page "Capstone Project Parameters and Requirements" in WTClass remain the full statement of the final project.
READ THIS FIRST: keep an AI log

This is the most important item in this announcement. The final project requires an "AI use" section in your root README or prototype/README.md that gives the tools and models you used, what you used each one for, and roughly how you used them. Unattributed use is an academic integrity violation. That requirement stands as it was posted.

The surest way to meet it is to keep an AI log as AI_LOG.md at the root of your repository. I strongly advise it. With a log, attribution becomes a habit rather than a reconstruction, your "AI use" section can summarize and link to it, and you and I can both see, without doubt, how AI took part in your work. Nothing gives you more confidence that your disclosure is complete.

How to keep it:

    Start it today, before any other work on the project. If you already keep a log under another name or in another folder, move it to AI_LOG.md at the root with git mv.
    Add an entry for each use or agent session: the date, the tool and model, the task, what came back, what you kept or changed, and how you checked it.
    Be specific. "Codex wrote load_data.py; I changed the join from the name field to the ID field and tested it on one record I already knew" is an entry. "Used AI for coding help" is not.
    Let your agent keep it. If you work with an agent such as Claude Code or Codex, instruct it to add an entry at every turn.
    Keep it as you go. Git records the date on which a file first appears and each change after it. A log kept as you work is strong evidence. One written at the end, or in one sitting, is weak.
    Make it agree with the repository. What the log says a tool wrote should match the code, and you should be able to explain it at the closeout.
    If you are not sure that your log is sufficient, ask me, and I will appraise it.

The stakes come from the requirements as posted. Use without attribution is an integrity violation, and a prototype that appears generated without evidence that you understand it cannot exceed 17 of its 25 points. Reporting no AI use when I have strong reason to believe otherwise puts your submission at the same risk. Most of us use these tools, and there is no shame in it. Use AI, and record every use.

The time left for the build is short because AI is an accelerant. You have planned to use it all term, and the time left is enough for a build made with it.
Due date and closeout

The final commit is due by 11:59 p.m. Central on Sunday, November 29, 2026, as posted in WTClass. Your closeout with me is then between Tuesday, December 1, and Friday, December 4. I need time to review your repository before we meet, so I hold no closeouts on November 30.
Two alternatives, by request

You can request one of two alternatives. Each one replaces the posted date only after I approve it.

    Early: final commit by 11:59 p.m. Central on Sunday, November 22, and a closeout between noon on Monday, November 23, and noon on Wednesday, November 25, when the university closes. This window has the fewest meeting times, and it leaves the least time for the build.
    Late: final commit by 11:59 p.m. Central on Sunday, December 6, and a closeout between noon on Monday, December 7, and the end of the day on Wednesday, December 9. This alternative carries no penalty, and it leaves enough time for my review and our meeting.

I cannot grade anything committed after 11:59 p.m. Central on December 6, and I hold no closeouts after December 9.
Your choice is required by November 15

Every student chooses one of the three: as posted (November 29), early (November 22), or late (December 6). Email me your choice by 11:59 p.m. Central on Sunday, November 15, 2026, even if you keep the posted date. I will confirm your choice by reply and place a confirmation file in your repository. That file is the record of your due date. If the file is changed or deleted, I will note the change and disregard it. If I have no email from you by November 15, your due date is the posted date of November 29.

If you want to change a confirmed choice, ask me before your confirmed due date. I will consider the request, and I may decline it. After your due date has passed, a change is not granted automatically. If I decline it, make arrangements with me at once.
Booking your closeout

The Calendly link for the closeouts will be posted no later than Saturday, November 14. It will offer times in all three windows. Book a closeout only in the window of your confirmed option, and only after you make your final commit. A closeout without a final commit for its window wastes your time and mine, and I may apply a penalty.
What you deliver 1. Commit each file at its exact path

I check every repository in the same way, by opening each required path in turn. A file at a different path or under a different name counts against you, even when I find it. A file that I cannot find counts as missing.
Path Contents
README.md	the root README
portfolio/BIO.md	your professional bio
portfolio/inventory/README.md	your skills inventory (Evolution 0)
portfolio/BA/README.md	your final Data Analytics appraisal
portfolio/DM/README.md	your final Data Mining and Management appraisal
portfolio/SS/README.md	your final Systems Development appraisal
portfolio/CN/README.md	your final Networking and Cybersecurity appraisal
proposal/proposal.md	your proposal, as approved or as revised
proposal/diagram.png or proposal/diagram.svg	your drawing of the project
proposal/consultation-response.md	your answers to my numbered questions
prototype/README.md	the prototype README
prototype/requirements.txt	the prototype's dependencies
prototype/data/	the data, or a script that retrieves it
deliverables/synthesis-paper.pdf or deliverables/synthesis-paper.md	the synthesis paper
deliverables/slides.pptx	the presentation slides
deliverables/video.mp4 or deliverables/video-link.md	the presentation video, or a link to it that opens without a login

Several repositories keep their work under a folder such as Capstone/ or Capstone-Project/. Move those files to the paths above. Also move your evolution folders with git mv, which keeps each file's history attached to it: evolution-0/ becomes portfolio/inventory/, and evolution-1/ to evolution-4/ become portfolio/BA/, portfolio/DM/, portfolio/SS/, and portfolio/CN/. Keep one copy of each appraisal, and delete drafts and duplicate copies that sit beside a required file.
2. Make the portfolio your final, polished work

Your portfolio holds the final version of Evolutions 0 to 4. Evolution 0 is your skills inventory (the courses, your strongest and weakest skills, and the scope of your prior work). Evolutions 1 to 4 are your appraisals of Data Analytics, Data Mining and Management, Systems Development, and Networking and Cybersecurity. Each of you has had the chance to revise and resubmit these. The versions in portfolio/ are the ones I score, so they have to be clean, complete, and the best work you can show.

Revise each one to answer every item in its feedback in your feedback/ folder, and add the work you have done since you wrote it. Copy every artifact that an inventory row or an appraisal cites into the repository, because I evaluate the repository at the deadline and a link to work stored elsewhere can change. Any item that your feedback asked you to fix and that is still in the portfolio at the deadline counts against the score. That includes a broken link, a claim with no sample, a secret key, and private data.

How I read the portfolio. I read the portfolio as the record of what the program prepared you to do, written for a reader outside the course, such as an employer. That reader should be able to start at your root README, reach your bio, the inventory, and the four appraisals without help, and open the work behind each claim. Your account of your strengths and weaknesses should be specific enough that a reader believes both. Each appraisal should end with where you stand in that area now, and show how the area connects to the others and to your project. I also read each piece against its feedback and check that you fixed what it asked for.
3. Build the prototype toward your one-year system

Start from the year. The full project is the system that one competent person could build in about a year of full-time work, and your paper projects your prototype to that point. Before you decide what the prototype does, work out what the system looks like at the end of that year: who uses it, what data it holds, what each of the four areas does in it, and how it keeps running and improving after its first release. A system that a month of work could finish is not a year's project, and a paper built on it will be thin.

Be careful with AI in that estimate. AI changes how fast some of the work goes, and it is easy to misjudge by how much, in either direction. If you argue that the full project would take less than a year because of AI, make that case from your own build: what took how long, and why the rest would go the same way. You may work out the projection with an AI tool, and that work goes in your AI log.

Then build toward it. The prototype is the part of that system that you can build with AI between now and your due date. It needs enough breadth and depth to show that the year is feasible. At the closeout you account for it. A prototype that is too thin shows little toward the year. A prototype more sophisticated than you can explain shows that the tool got ahead of you. Size it by what you can explain:

    Explain each piece you keep. For every module, dataset, and design decision, you can say what it does, why it is built that way, and what you would change. If you cannot, study it or cut it before your due date.
    Have your agent quiz you. Ask it to question you on your own repository as I would at the closeout: one record's path from source to screen, a join, a test, a trade-off you made. Answer without looking, then check the code. Log these sessions too.
    Keep it on one line. Each feature follows from your proposal and points toward your one-year system. A feature that serves neither is one more thing you have to defend.
    Grow it in steps you can follow. Add one piece, run it, read it, commit it. A large change that you have not read is how a tool gets ahead of you.

It has to run. SS is required because the prototype must function. I need to see your data go in, change, and come out: one program that I start with one command from your README, and that carries real data through each area's step. A notebook can be part of that program, and cells that run in order are good evidence, but a notebook with no system around it does not meet the parameters. Documents that describe what the system should do are not a prototype. A folder of loose scripts that I have to run in an order I work out myself is not one either. With AI to help you, connecting the steps into one program is within reach.

Balance the parts. No single part carries the prototype. The lighter the tool you choose for one part, the more I expect from the others. The configurations below come from this term's proposals. For each one I give more than one place where the depth can go. Choose what fits your project; this is not a checklist.

    A Streamlit, Gradio, or Dash screen over a SQLite database. The screen is quick to build, so the depth goes elsewhere. It can go into the data work (a retrieval script that I can rerun, or a match across sources that you can show is correct), into the analysis (a method compared with a simple baseline, or a result checked against a case you already know), or into a check that stops bad data before it reaches the screen.
    A Django or Flask application. An AI tool generates models, views, and forms quickly, so the framework alone is not maturity. Show it in what the application does with real data: a schema that you designed for your question, queries that you can explain, tests on the path from input to result, or work that runs on a schedule rather than only when someone clicks.
    A command-line pipeline with a small interface. The depth is in the stages. Each stage can check its input, record what it did, or stop cleanly on bad data, and one command runs the stages in order.
    A notebook for the analysis. Keep the retrieval and the data layer outside the notebook, so that the notebook reads from the system instead of being the system. The analysis then goes beyond one library call on one table, for example by comparing methods or by testing a result on data the method did not see.
    CN as one of your areas. Make it a step in the path rather than a paragraph about security. It can be a check that stops the run when a source file has changed, validation of every input before it reaches the database, keys kept out of the repository, or an access rule that the prototype enforces.

Where one part of your prototype is light, go deeper in another, and be ready to explain the choice.

Make it start from a fresh clone. I run your prototype by cloning the repository into a new folder and following prototype/README.md. The README states:

    what the project is and what problem it addresses;
    how SS and at least two other areas are integrated in it, and what breaks without each;
    the Python version;
    how to install the dependencies from prototype/requirements.txt;
    how to get the data into prototype/data/, and the command that starts the prototype;
    each tool that is not Python, with the approval recorded in feedback/proposal.md;
    a provenance table for each dataset: who produced it, the terms of use, the date you obtained it, and each change between the source and the repository;
    which data, if any, are synthetic, and how they were generated.

The data must meet the four conditions in the parameters document (relevance, accountability, availability, and quality). The prototype must deliver what your proposal promised. If it does not, the README and the root README say what changed and why.

How I read the prototype. I run it as a stranger would, with nothing but your README, and I expect it to start and to carry real data along the complete path that your proposal describes. Each area should do work that the prototype would lose without it. I also read the code and the data as work you will explain at the closeout: where each dataset came from, what you changed in it, and why the prototype is built the way it is.
4. Write the synthesis paper

The paper runs five to ten pages. It is the written case for your synthesis, and it:

    defines each of the four areas in your own words;
    explains how the areas work together in your project, and accounts for all four, including any that your prototype does not integrate;
    supports each point with your appraisals and portfolio artifacts, and cites them rather than summarizing them;
    argues why the prototype is a feasible synthesis;
    ends with your one-year system, and for each part of that projection states what the prototype has already shown that makes it feasible.

Make the paper the bridge. The paper connects you, your prototype, and your one-year system, and your presentation and closeout draw on it. Three connections carry it:

    You and the project. Say why this project reflects your interests and your work, and draw on the strengths and weaknesses that your portfolio states. A reader should see that you chose the project and that you drive it.
    The prototype's decisions. Explain why you built the prototype the way you did: the data, the tools, the areas it integrates, and what you left for later.
    The year ahead. Write the one-year system out in full: how it grows from the prototype, what each area adds, which data and users it takes on, and what has to come first. Tie each step to something that the prototype already does. Say which of your weaknesses the full project depends on, and how the year would close them. A projection that a month of work could reach is too small, and a projection that rests on what AI might do, rather than on what your build shows, is not supported.

How I read the paper. I read it as an argument, not as a report on your work. It makes one claim about your synthesis, of the four areas and of your own current and growing expertise, and it supports that claim with your own evidence. Your definitions should show that you understand each area, and your account of how the areas depend on one another should agree with what your prototype does. The paper should read as distinct from your appraisals, and it should fit within its length.

Using AI on the paper. You may use AI on the paper, as on the rest of the project. Use it to sharpen your argument, not to supply one:

    Write your claim and your outline yourself, in your own words, before any drafting.
    Anchor each paragraph in your repository: a file, a commit, an appraisal section, or a result from your prototype.
    Work section by section with small requests, such as "tighten this paragraph against these three files," rather than "write ten pages."
    Ask your agent to mark passages that read as generic, or that you could not explain without notes, and rewrite those in your own words.
    Have your agent interview you on the paper's claims, and keep the questions and your answers in your AI log.

Ten pages is a limit, not a target. At the closeout I will ask you about claims in your paper.
5. Record the presentation

The video runs at least five and at most fifteen minutes, and it is part of your final commit. You do not give the presentation at the closeout. I watch it before we meet.

Spend most of it on the prototype running on real data along its complete path, and say which area acts at each step. As you go, show what each step makes feasible for your one-year system, so that the walkthrough and the projection form one account rather than two. Open with who you are and the portfolio work the project builds on, and close with the paper's one-year projection. The paper makes the written case, and the video is where I hear you make it in your own words.

Ideally, appear on camera; picture-in-picture over your screen is fine. Narrate it yourself, because a generated voice or avatar does not show me you. If you have a reason to record a voiceover only, tell me before you record.

How I read the presentation. I watch it as a walk through your work for a viewer who has not opened your repository. It shows the prototype working, and it connects your portfolio, your paper, and your one-year system. It stays within its length.
6. Book and attend your closeout

The closeout is a thirty-minute meeting that every student has. It is the debrief in the assignment. You are accountable for your work, and the closeout is where I see that. It follows the same order for everyone, so that you can prepare for it:

    Opening. In about two minutes, in your own words: the problem, who it serves, and why your project is a synthesis.
    The live run. Start the prototype from your README. I may ask you to keep it running for five minutes or more.
    Questions from your own work. I will ask why you built it as you did, ask you to trace one record from its source to the screen, ask you to make a small change on the spot, ask you to connect a claim in your paper or an appraisal to the code or data behind it, and ask what you would do next and what you cannot yet do.
    Closing. The strongest part of your work, and the limitation you would address first.

Practice this with your agent: have it run the same order on your own repository, answer without notes, and keep the sessions in your AI log. If an AI tool wrote part of the work, be ready to explain why you accepted what it produced. If you have a documented accommodation, arrange it with me before your closeout.
7. Disclose AI use

The root README or prototype/README.md carries an "AI use" section. It gives the tools and models you used, what you used each one for, and how you used it. If you keep AI_LOG.md, as I advise above, the section can summarize it and link to it.
Basis for evaluation

I read your repository as one case. The portfolio shows what the program prepared you to do, with the work itself in the repository. The prototype shows at least three areas working together on real data, and it has to start from your README. The paper argues that the prototype is a synthesis and carries it one year forward. The video and the closeout are where you explain and defend all of it. A missing prototype or paper, or a paper or video outside its length, costs far more than a weak section does. Make sure that each piece is present and within its limits before you polish any one of them. The advice given here is consistent with the evaluation strategy that will be used.
Before your final commit

    Open each required path on GitHub and confirm that the file is there.
    Open the root README on GitHub and follow every link.
    Clone the repository into a new folder and follow prototype/README.md until the prototype starts.
    Search the whole commit history for credentials, API keys, scan results, and other private data. Anything committed at any point stays readable in the history after you delete it from the current files.

If something outside your control threatens your confirmed due date, contact me before that date.
