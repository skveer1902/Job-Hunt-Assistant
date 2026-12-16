"""Application emails modelled on real ones (personal details removed)."""

import pytest

from job_hunt_assistant.tracking import classify, company_from_sender, next_status, norm_company

CASES = [
    # (sender, subject, body, kind, company, role)
    ('"IBM Talent Acquisition" <talent@ibm.com>', "Your IBM Application Status",
     "IBM Careers Ref: 148101 - Confluent Entry Level Software Engineer 2027 - Bellevue\nDear Alex,\n"
     "We regret to inform you that, after careful consideration, we have decided not to move forward.",
     "rejected", "IBM", None),
    ('"IBM Talent Acquisition" <talent@ibm.com>',
     "You have successfully submitted your IBM job application - Confluent Entry Level Software Engineer 2027",
     "Dear Alex,\nThank you for applying to the role of Confluent Entry Level Software Engineer 2027 - Bellevue. ",
     "applied", "IBM", "Confluent Entry Level Software Engineer 2027 - Bellevue"),
    ("KLAHR@workday.kla.com", "Thank you for your application!",
     "Alex, Thank you for applying to our Software Engineering Intern position, 2641572. We will review your profile.",
     "applied", "KLA", "Software Engineering Intern"),
    ("careers@fdmgroup.com", "We’ve received your application",
     "Hi Alex, Thank you for your recent application for the position of Software Engineering Practice . "
     "Unfortunately, we are unable to proceed with your application.",
     "rejected", "Fdmgroup", "Software Engineering Practice"),
    ("no-reply@us.greenhouse-mail.io", "Thank you for applying to iTradeNetwork, Inc.",
     "Alex, Thanks for applying to iTradeNetwork, Inc.. Your application has been received and we will review it right away.",
     "applied", "iTradeNetwork, Inc", None),
    ("notify@dayforce.com", "Application Received - Amphenol: Junior Software Engineer (IT) - Alex",
     "Thank you for your interest in the Junior Software Engineer (IT) position at Amphenol. We have successfully received your application.",
     "applied", "Amphenol", "Junior Software Engineer (IT)"),
    ("notify@dayforce.com", "Amphenol Application Update on Junior Software Engineer (IT) - Alex",
     "Dear Alex, Thank you for your application for the position of Junior Software Engineer (IT). This message is to inform you "
     "that we have decided to move forward with other candidates.",
     "rejected", "Amphenol", "Junior Software Engineer (IT)"),
    ("team@hi.wellfound.com", "Application to Prachub successfully submitted",
     "Your application has been submitted!\n\n If there's a match, we will make an email introduction.\n\n"
     " * Junior Software Engineer\n<https://wellfound.com/jobs/1>\n * Prachub · San Francisco · Remote\n\n"
     " You applied today\n\n Schedule your first interview\n",
     "applied", "Prachub", "Junior Software Engineer"),
    ("guidewire@myworkday.com", "Thank you for your application for AI Engineer- Applied AI at Guidewire Software",
     "Hi Alex, Thank you for your interest in Guidewire Software! We wanted to let you know we received your application.",
     "applied", "Guidewire Software", None),
    ("no-reply@us.greenhouse-mail.io", "Thank you for applying for the Junior AI Engineer position at Vertex Service Partners",
     "Dear Alex, Thank you for submitting your application for the Junior AI Engineer position with Vertex Service Partners!",
     "applied", "Vertex Service Partners", "Junior AI Engineer"),
    ("inbox@updates.haystackapp.io", "Outmarket confirmed your application",
     "Outmarket confirmed your application Hi Alex, This employer has confirmed they received it.",
     "applied", "Outmarket", None),
    ("noreply@candidates.workablemail.com", "Thanks for applying to Creative Chaos",
     "Creative Chaos Your application for the Full Stack Engineer - Python+React job was submitted successfully.",
     "applied", "Creative Chaos", "Full Stack Engineer - Python+React"),
    ("jobs@emendatallc.com", "Information about your application to Emendata",
     "Hi Alex, Thank you for applying to the Data Analyst position at Emendata. We really appreciate your interest "
     "in joining our team, but unfortunately we have decided to pursue other candidates.",
     "rejected", "Emendata", "Data Analyst"),
    ("no-reply@affirm.com", "Your Application to Affirm",
     "Hi Alex,\n\nI hope this message finds you well! I wanted to thank you for your interest in Affirm and giving us the "
     "opportunity to consider you for the Analyst, Early Career (Full Stack) role.\n\nUnfortunately, we are not moving "
     "forward with your application at this time.",
     "rejected", "Affirm", "Analyst, Early Career (Full Stack)"),
    ('"Ramp Talent Team" <no-reply@ashbyhq.com>', "Update on your application to Ramp",
     "Hi Alex,\n\nThank you for your interest in joining Ramp. We've reviewed your application and, unfortunately, will not "
     "be moving forward with your candidacy for the Software Engineer, Backend, Forward Deployed opening.",
     "rejected", "Ramp", "Software Engineer, Backend, Forward Deployed"),
    ("recruiting@globex.com", "Interview for Backend Engineer at Globex",
     "Hi Alex, thanks for applying! We'd like to schedule a 30 minute phone screen. Please share your availability this week.",
     "interview", "Globex", None),
    ("talent@initech.com", "Your Initech Application",
     "Hi Alex, next we'd like you to complete a coding assessment on HackerRank within 7 days.",
     "interview", "Initech", None),
    ("people@acme.com", "Offer from Acme", "Hi Alex, we are delighted to extend you an offer for the AI Engineer role!",
     "offer", "Acme", "AI Engineer"),
]


@pytest.mark.parametrize("sender,subject,body,kind,company,role", CASES, ids=[c[1][:40] for c in CASES])
def test_real_world_emails(sender, subject, body, kind, company, role):
    event = classify(sender, subject, body)
    assert event is not None
    assert event.kind == kind, event
    assert event.company == company, event
    if role:
        assert event.role == role, event


@pytest.mark.parametrize("sender,subject,body", [
    ("noreply@jobright.ai", "Microsoft just posted a 89% match Applied Scientist", "Always be the first to apply"),
    ("phil@ziprecruiter.com", "Invonto LLC wants your application", "You've already taken the first step"),
    ("inbox@updates.haystackapp.io", "15 employers confirmed your applications", "These employers have confirmed..."),
    ("friend@example.com", "lunch?", "Want to grab lunch tomorrow?"),
])
def test_not_application_updates(sender, subject, body):
    assert classify(sender, subject, body) is None


def test_company_from_sender():
    assert company_from_sender('"Ramp Talent Team" <no-reply@ashbyhq.com>') == "Ramp"
    assert company_from_sender("guidewire@myworkday.com") == "Guidewire"
    assert company_from_sender("no-reply@us.greenhouse-mail.io") is None


def test_norm_company():
    assert norm_company("iTradeNetwork, Inc.") == norm_company("ITradeNetwork") == "itradenetwork"


@pytest.mark.parametrize("current,event,expected", [
    (None, "applied", "applied"), ("saved", "applied", "applied"), ("applied", "applied", None),
    ("interviewing", "applied", None),          # an old confirmation can't undo an interview
    ("applied", "interview", "interviewing"), ("interviewing", "rejected", "rejected"),
    ("rejected", "applied", None), ("offer", "rejected", None), ("withdrawn", "interview", None),
    (None, "rejected", "rejected"),
])
def test_next_status(current, event, expected):
    assert next_status(current, event) == expected


# ------------------------------------------------------------ board updates --

def _mail(i, sender, subject, body, when):
    from job_hunt_assistant.gmail import AlertEmail
    return AlertEmail(f"a{i}", sender, subject, when, body)


def test_emails_update_the_board_and_stats(tools):
    from .test_alerts import FakeGmail

    existing = tools.save_application("Affirm", "Analyst, Early Career (Full Stack)", status="saved")
    gm = FakeGmail([])
    gm.app_emails = [
        # out of order on purpose: processing must go oldest first
        _mail(3, "no-reply@affirm.com", "Your Application to Affirm",
              "Unfortunately, we are not moving forward with your application for the Analyst, Early Career (Full Stack) role.",
              "2026-12-10T16:00:00+00:00"),
        _mail(1, "no-reply@us.greenhouse-mail.io", "We’ve received your application for Analyst, Early Career (Full Stack) at Affirm",
              "Thank you for applying for the Analyst, Early Career (Full Stack) position at Affirm!", "2026-12-01T15:00:00+00:00"),
        _mail(2, "no-reply@us.greenhouse-mail.io", "Thank you for applying for the Junior AI Engineer position at Vertex Service Partners",
              "Thank you for submitting your application for the Junior AI Engineer position with Vertex Service Partners!",
              "2026-12-02T15:00:00+00:00"),
        _mail(4, "recruiting@vertexservicepartners.com", "Interview for Junior AI Engineer at Vertex Service Partners",
              "We'd like to schedule a phone screen. Please share your availability.", "2026-12-05T15:00:00+00:00"),
        _mail(5, "friend@example.com", "lunch", "Lunch tomorrow?", "2026-12-06T15:00:00+00:00"),
    ]
    tools.gmail = gm
    r = tools.track_applications()
    assert r == {"application_emails": 5, "applications_added": 1, "applications_updated": 3}

    affirm = tools.store.get_application(existing["id"])
    assert affirm["status"] == "rejected"
    assert [h["status"] for h in affirm["history"]] == ["saved", "applied", "rejected"]
    assert affirm["history"][1]["changed_at"].startswith("2026-12-01")   # dated by the email

    vertex = [a for a in tools.store.list_applications() if a["company"] == "Vertex Service Partners"][0]
    assert vertex["status"] == "interviewing" and vertex["title"] == "Junior AI Engineer"

    # Nothing is processed twice.
    assert tools.track_applications()["application_emails"] == 0

    stats = tools.stats(tz_offset_minutes=-300, days=30)
    assert stats["funnel"] == {"applied": 2, "responded": 2, "interviewing": 1, "offer": 0}
    assert stats["response_rate"] == 100 and stats["interview_rate"] == 50
    assert stats["median_days_to_response"] in (3, 9)
    assert {u["company"] for u in stats["recent_updates"]} == {"Affirm", "Vertex Service Partners"}


def test_same_company_different_role_is_tracked_separately(tools):
    tools.save_application("Amphenol", "Hardware Technician", status="applied")
    from .test_alerts import FakeGmail
    gm = FakeGmail([])
    gm.app_emails = [_mail(1, "notify@dayforce.com", "Application Received - Amphenol: Junior Software Engineer (IT) - Alex",
                           "Thank you for your interest in the Junior Software Engineer (IT) position at Amphenol.",
                           "2026-12-10T15:00:00+00:00")]
    tools.gmail = gm
    assert tools.track_applications()["applications_added"] == 1


def test_follow_ups(tools):
    old = tools.save_application("Initech", "Engineer", status="applied", changed_at="2026-01-01T12:00:00+00:00")
    stats = tools.stats()
    assert [f["id"] for f in stats["follow_ups"]] == [old["id"]]


# Real emails that were misread before (Dec 2026), names changed.
@pytest.mark.parametrize("sender,subject,body,kind,company,role", [
    ('"Medpace, Inc. @ icims" <medpace+autoreply@talent.icims.com>', "Thank you for applying at United Kingdom, London",
     "Dear Alex,\n\nThank you very much for your recent application to the AI Engineer position at Medpace, Inc.. We have received "
     "your resume and will contact you should there be interest in discussing employment opportunities.  If you are not selected "
     "for current employment opportunities, we will keep your resume on file for future consideration.",
     "applied", "Medpace", "AI Engineer"),
    ("guidewire@myworkday.com", "Thank you for your application for AI Engineer- Applied AI at Guidewire Software",
     "Hi Alex,\n\nThank you for your interest in Guidewire Software! We wanted to let you know we received your application for "
     "AI Engineer- Applied AI , and we are delighted. Our team will review your application and will be in touch if your "
     "qualifications match our needs for the role. If you are not selected for this position, keep an eye on our jobs page.",
     "applied", "Guidewire Software", None),
    ('"IBM Talent Acquisition" <talent@ibm.com>',
     "You have successfully submitted your IBM job application - Confluent Entry Level Software Engineer 2027 - Bellevue",
     "Dear Alex,\n\nThank you for applying to the role of Confluent Entry Level Software Engineer 2027 - Bellevue - 148101 at IBM.\n\n"
     "What to expect next:\n\n• Depending on the role, you may be notified via email in the next 7 days to complete 1-2 assessments.\n\n"
     "• Selected candidates will move forward to the interview stage.\n",
     "applied", "IBM", None),
    ('"Indeed Apply" <indeedapply@indeed.com>', "Indeed Application: Junior AI Engineer",
     "Your application has been submitted. Good luck!\nIf you notice an error in your application, please Contact Indeed",
     "applied", "Unknown employer (via Indeed)", "Junior AI Engineer"),
])
def test_previously_misread(sender, subject, body, kind, company, role):
    event = classify(sender, subject, body)
    assert (event.kind, event.company) == (kind, company), event
    if role:
        assert event.role == role, event


def test_real_rejections_still_count():
    # A rejection that also mentions a hypothetical must still be a rejection.
    e = classify("jobs@acme.com", "Your application to Acme",
                 "If you have questions, reply here. Unfortunately, we will not be moving forward with your application.")
    assert e.kind == "rejected"


def test_correcting_a_misread_rejection_fixes_the_stats(tools):
    from .test_alerts import FakeGmail
    gm = FakeGmail([])
    gm.app_emails = [
        _mail(1, "jobs@acme.com", "Thanks for applying to Acme", "Thank you for applying to the Engineer role at Acme.",
              "2026-12-10T15:00:00+00:00"),
        _mail(2, "jobs@acme.com", "Your application to Acme", "Unfortunately, we will not be moving forward.",
              "2026-12-12T15:00:00+00:00"),
    ]
    tools.gmail = gm
    tools.track_applications()
    app = tools.store.list_applications()[0]
    assert app["status"] == "rejected" and tools.stats()["funnel"]["responded"] == 1

    fixed = tools.update_application_status(app["id"], "applied")      # the user corrects it
    assert fixed["status"] == "applied"
    assert [h["status"] for h in fixed["history"]] == ["applied"]       # the wrong rejection is gone
    stats = tools.stats()
    assert stats["funnel"]["responded"] == 0 and stats["rejected"] == 0
    rejected = [u for u in stats["recent_updates"] if u["kind"] == "rejected"][0]
    assert rejected["action"] == "corrected" and rejected["app_status"] == "applied"   # shown as corrected in the feed
