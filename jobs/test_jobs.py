"""
test_jobs.py - the Job Scout must show the right jobs and hide the wrong ones.
Run: python jobs/test_jobs.py
"""
import json, os, sys
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scout  # noqa: E402

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def mk(title, location="Worldwide", days=1, description="", tags=()):
    return scout.job(title, "Acme", "https://example.com/j", "Test", location,
                     NOW - timedelta(days=days), description, tags)


def test_ai_trainer_worldwide_scores_high():
    j = scout.score_job(mk("AI Trainer (English) - Freelance", days=1), NOW)
    assert j and j["group"] == "AI training" and j["score"] == 8, j


def test_wrong_level_or_skills_hidden():
    assert scout.score_job(mk("Senior AI Trainer"), NOW) is None
    assert scout.score_job(mk("Machine Learning Engineer"), NOW) is None
    assert scout.score_job(mk("Data Annotation Manager"), NOW) is None


def test_prompt_engineer_allowed():
    assert scout.score_job(mk("Prompt Engineer - AI writing"), NOW) is not None


def test_region_locked_jobs_hidden():
    assert scout.score_job(mk("Data Labeling Specialist", location="USA Only"), NOW) is None
    assert scout.score_job(mk("Virtual Assistant", location="Europe"), NOW) is None
    assert scout.score_job(mk("Virtual Assistant", location="Remote - US"), NOW) is None


def test_africa_and_emea_count_as_open():
    for loc in ("EMEA", "Africa", "Nigeria", "Lagos, Nigeria"):
        j = scout.score_job(mk("Content Writer", location=loc), NOW)
        assert j and j["score_parts"]["location"] == 2, (loc, j)


def test_other_language_gigs_hidden():
    assert scout.score_job(mk("German AI Rater"), NOW) is None
    assert scout.score_job(mk("Japanese Annotation Specialist"), NOW) is None


def test_old_jobs_dropped_and_freshness_scored():
    assert scout.score_job(mk("AI Trainer", days=40), NOW) is None
    assert scout.score_job(mk("AI Trainer", days=5), NOW)["score_parts"]["fresh"] == 1
    assert scout.score_job(mk("AI Trainer", days=20), NOW)["score_parts"]["fresh"] == 0


def test_description_only_match_scores_lower():
    j = scout.score_job(mk("Remote Specialist", description="You will do data labeling for AI models"), NOW)
    assert j and j["score_parts"]["role"] == 1


def test_unrelated_job_hidden():
    assert scout.score_job(mk("Truck Driver"), NOW) is None


def test_parsers_read_each_source():
    remotive = json.dumps({"jobs": [{"title": "AI Trainer", "company_name": "A", "url": "u",
                                     "candidate_required_location": "Worldwide",
                                     "publication_date": "2026-12-17T10:00:00", "description": "<p>x</p>",
                                     "category": "Writing", "job_type": "contract"}]})
    remoteok = json.dumps([{"legal": "notice"}, {"position": "Data Annotator", "company": "B",
                                                  "url": "u", "location": "Worldwide",
                                                  "epoch": 1797500000, "description": "x", "tags": ["ai"]}])
    wwr = ("<rss><channel><item><title>C Corp: Virtual Assistant</title><link>u</link>"
           "<region>Anywhere in the World</region><pubDate>Wed, 16 Dec 2026 10:00:00 +0000</pubDate>"
           "<description>&lt;p&gt;x&lt;/p&gt;</description></item></channel></rss>")
    hima = json.dumps({"jobs": [{"title": "Research Assistant", "companyName": "D",
                                 "applicationLink": "u", "locationRestrictions": [],
                                 "pubDate": 1797500000, "excerpt": "x"}]})
    assert scout.from_remotive(remotive)[0]["title"] == "AI Trainer"
    assert scout.from_remoteok(remoteok)[0]["title"] == "Data Annotator"
    w = scout.from_wwr(wwr)[0]
    assert (w["company"], w["title"]) == ("C Corp", "Virtual Assistant"), w
    assert scout.from_himalayas(hima)[0]["location"] == "Worldwide"


def test_us_only_in_title_beats_anywhere_location():
    # real We Work Remotely posts from the first run
    assert scout.score_job(mk("Intuit TurboTax, Customer Support Representative (US-REMOTE)",
                              location="Anywhere in the World"), NOW) is None
    assert scout.score_job(mk("US ONLY! REMOTE- Customer Service! $16+/hour",
                              location="Anywhere in the World"), NOW) is None
    assert scout.score_job(mk("Native Australian English Speakers - Remote Freelance Projects",
                              location="Worldwide"), NOW) is None


def test_south_africa_is_not_open_to_nigeria():
    assert scout.score_job(mk("Legal File Management Assistant",
                              location="Brazil, South Africa, United States"), NOW) is None


def test_generic_word_in_description_does_not_match():
    # real first-run false matches: a trader and a clerk whose text mentioned "researcher" / "llm"
    assert scout.score_job(mk("DeFi Trader", description="work with our researcher team"), NOW) is None
    assert scout.score_job(mk("Shipping Receiving and Inventory Clerks", location="Remote",
                              description="LLM company warehouse"), NOW) is None


def test_same_job_on_two_boards_is_one_job():
    a = mk("AI Trainer"); b = dict(a); b["source"] = "Other"
    assert scout.key(a) == scout.key(b)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("All job scout tests passed.")
