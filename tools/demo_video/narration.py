"""Narration for the DocuMind AI demo video, one entry per scene (order = video order)."""

SCENES = [
    ('title', "DocuMind AI: a legal records intelligence system. A final-year project by Hammad Khawar and Usman, "
              "at COMSATS University Islamabad, Vehari Campus, supervised by Doctor Umar Rashid."),
    ('landing', "Law firms and legal departments keep thousands of contracts, policies and handwritten records. "
                "Finding one clause, or proving who saw a document, can take hours. DocuMind AI turns these records "
                "into something you can ask, check and audit. It runs as a Django back end, a Vue front end, "
                "PostgreSQL with vector search, and a background worker that reads every upload. "
                "We sign in as Sana Riaz, a legal manager."),
    ('records', "When a document is uploaded, the worker reads it, splits it into sections, and pulls out its key "
                "facts: parties, dates, terms and notice periods. They land in this records register, where every "
                "fact links back to the page it came from."),
    ('fact', "First, a simple fact. When was the NDA with Acme signed? The system sees this is a lookup, so it reads "
             "the date from the records register it built when the document was uploaded. No language model writes "
             "this answer, which is why it takes about a second. Every answer has a source: Open page shows the "
             "exact line, highlighted."),
    ('law', "Next, a question about the law itself: what does the Contract Act say about agreements without "
            "consideration? DocuMind searches the Act by meaning and by keywords, with a search model we fine-tuned "
            "on contracts annotated by lawyers. It writes the answer only from the passages it found, and numbers "
            "every claim. A second model then checks each citation against its source. Every answer also shows "
            "how it was answered: the route the question took, and the passages it searched. Clicking a citation opens "
            "Section 25 on its page."),
    ('compare', "Questions across many records get a table. Comparing the termination notice in all our NDAs gives "
                "one row per agreement, and every value links to its page. The differences underneath are computed "
                "from the table, so they cannot misstate a value."),
    ('policy', "Every record is also checked against the firm's own handbook. The handbook says an NDA longer than "
               "five years needs partner approval. The Orion Ventures NDA runs for seven years, so it is flagged, "
               "and the rule is quoted with its page."),
    ('versions', "When a new version is uploaded, the old one is kept, and the system summarises what changed: the "
                 "term went from two to three years, and the notice period from thirty to sixty days, each with its "
                 "page."),
    ('handwriting', "Many records in Pakistani offices are handwritten. Here we upload a handwritten page without "
                    "telling the system what it is. It reads the page with Tesseract first, sees the confidence is "
                    "low, and sends it to a vision model. On eighty real handwritten pages, this cut character "
                    "errors from forty-nine percent to thirteen. Facts it is unsure about go to a review queue for "
                    "a person to confirm."),
    ('review', "This is the review queue. Facts the system is not sure about, read from handwriting or a scan, or "
               "with a quote it could not find on the page, wait here. A manager confirms or corrects each one, and "
               "every change is kept with who made it, when, and why."),
    ('extras', "Control K opens a quick search across documents, pages and past questions. And the interface comes "
               "in light and dark modes, or follows the device's own setting."),
    ('employee', "Access control is applied before any search. Bilal works in the legal department. When he asks "
                 "for the salary in an HR employment contract, the assistant cannot answer, because that contract "
                 "was filtered out before the search began. It is not even in his document list."),
    ('hr', "Ayesha, in HR, can open the same contract. Access depends on role, department and named people, and "
           "our tests cover every role against every access level."),
    ('audit', "Finally, the auditor can read everything but change nothing. Every sign-in, view, question and "
              "upload from this demo is in the activity log, which is append-only. Not even the admin can edit it."),
    ('outro', "We evaluated every part on public datasets. Ninety-four and a half percent of questions find the "
              "right passage in the top five results, ninety and a half percent of answers were judged correct, "
              "and sixty-seven automated tests cover the system. DocuMind AI. Thank you for watching."),
]
